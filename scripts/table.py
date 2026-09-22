"""生成「原名 / 清洗后」对照表 + 待联网清单（agent 的第 1 步工具）。

这是「模型调工具」链路的入口：**读订单 → 清洗 → 本地匹配 → 出对照表 xlsx**，
并把工具处理不了的部分（未命中项）连同本地候选、建议搜索词一起交给模型，
由模型去联网查证、给用户选项、再调 archive.py 写回。

工具负责确定性的事（清洗、精确匹配、相似度排序、读写 xlsx/SQLite）；
模型负责需要判断的事（联网查证、版本取舍、向用户确认）。

产物：
  * `data/match_output/对照表_{订单名}.xlsx`（人类可直接看的工单）
  * stdout JSON：`items`（未命中项 + 候选 + 建议搜索词）/ `matched` 摘要 / `needs_web_search` 计数

用法：
    py -3 scripts/table.py --file "data/raw/9.29.xlsx"
    py -3 scripts/table.py --file ... --top 5 --min-score 0.3
    py -3 scripts/table.py --file ... --no-write     # 只出 JSON，不落盘
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402

# 与 queue.py 共用同一套打分实现（_common 里）；订单三列读取 + 多版本消歧也在 _common
from _common import (  # noqa: E402
    HIGH_CONFIDENCE,
    REVIEW_FLOOR,
    group_songs_by_clean,
    pick_version,
    rank_candidates,
    read_order_rows,
    resolve_both,
)

COLUMNS = ["序号", "原名", "清洗后", "匹配状态", "命中曲目", "BV号", "时间段",
           "别名清洗形态", "本地候选(前3)", "处理结果", "依据"]


def _resolve_order(explicit: str | None, raw_dir: str) -> str:
    if explicit:
        path = os.path.abspath(explicit)
        if not os.path.isfile(path):
            C.fail(f"订单文件不存在：{path}", code=5)
        if not path.lower().endswith(".xlsx"):
            C.fail(f"只支持 .xlsx（项目全部读取链路都是 openpyxl）：{path}", code=5)
        return path

    candidates = sorted(glob.glob(os.path.join(raw_dir, "*.xlsx")))
    if not candidates:
        C.fail(f"{raw_dir} 里没有 .xlsx 订单。请放入订单表，或用 --file 指定路径。",
               code=5, raw_dir=raw_dir)
    if len(candidates) > 1:
        C.fail("raw 目录里有多个 xlsx，无法判断用哪个，请用 --file 指定。",
               code=5, candidates=candidates)
    return candidates[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="生成「原名/清洗后」对照表 + 待联网清单")
    parser.add_argument("--file", default=None, help="订单 xlsx；省略则用 data/raw 里唯一的 xlsx")
    parser.add_argument("--top", type=int, default=5, help="每条未命中项返回几个本地候选，默认 5")
    parser.add_argument("--min-score", type=float, default=0.3, help="候选相似度下限，默认 0.3")
    parser.add_argument("--limit", type=int, default=None, help="只处理前 N 条（冒烟用）")
    parser.add_argument("--no-write", action="store_true", help="只输出 JSON，不写 xlsx")
    args = parser.parse_args()

    C.bootstrap()

    import pandas as pd  # noqa: PLC0415

    from config import Config  # noqa: PLC0415
    from src.cleaner import clean_song_name  # noqa: PLC0415
    from src.memory.memory_manager import MemoryManager  # noqa: PLC0415

    if not os.path.isfile(Config.PATHS["db"]):
        C.fail(
            "数据库尚未初始化（data/db/songs.db 不存在）。本工具靠本地曲库做精确匹配与候选排序，"
            "请先跑 scripts/migrate.py（需要 data/db/master.xlsx）或 scripts/build_db.py 建库。",
            code=4,
            db_path=Config.PATHS["db"],
        )

    memory = MemoryManager()
    songs = memory.get_all_songs()
    if not songs:
        C.fail("本地曲库为空（songs 表 0 行），无法匹配。请先导入曲库。", code=6, songs=0)

    order = _resolve_order(args.file, Config.PATHS["raw"])
    base = os.path.splitext(os.path.basename(order))[0]

    df = pd.read_excel(order)
    order_rows = C.read_order_rows(df, clean_song_name)
    if args.limit:
        order_rows = order_rows[: args.limit]
    if not order_rows:
        C.fail(f"{order} 找不到可用曲名（第 1 列必须是文本）。", code=5)

    grouped = C.group_songs_by_clean(songs, clean_song_name)

    rows: list[dict] = []
    items: list[dict] = []
    counts = {"alias": 0, "exact": 0, "exact_ci": 0, "not_found": 0}
    ambiguous_count = 0

    for i, orow in enumerate(order_rows, 1):
        raw = orow["raw"]
        cleaned = orow["clean"]
        playlist_time = orow.get("playlist_time")  # None=歌单无该列，""=有列但空
        playlist_bv = orow.get("playlist_bv")      # None=歌单无该列，""=无/抽不出

        cleaned_res, raw_res = resolve_both(memory, raw, clean_song_name)
        canon = cleaned_res["canonical"] or raw_res["canonical"]
        src = cleaned_res["source"] if cleaned_res["canonical"] else raw_res["source"]
        if not canon:
            src = "not_found"
        counts[src] = counts.get(src, 0) + 1

        # 命中：同名多版本消歧 + 时间段/BV 来源（订单优先，数据库回落）
        rec = None
        bv_id = ""
        time_period = ""
        time_src = ""
        ambiguous_note = ""
        if canon:
            versions = grouped.get(clean_song_name(canon), [])
            if not versions:  # 防御：别名指向的名字理论上必在库里，兜底再查一次
                fb = memory.get_song_by_name(canon)
                versions = [fb] if fb else []
            picked, ambiguous, note = C.pick_version(versions, playlist_bv or "")
            if picked:
                rec = picked
            if ambiguous:
                ambiguous_note = note
                ambiguous_count += 1
            bv_id = (rec or {}).get("bv_id", "") or ""
            if playlist_time not in (None, ""):
                time_period, time_src = playlist_time, "订单"
            else:
                time_period, time_src = (rec or {}).get("time_period", "") or "", "数据库"

        candidates: list[dict] = []
        if not canon:
            candidates = rank_candidates(raw, songs, clean_song_name, args.top, args.min_score)

        top = candidates[0] if candidates else None
        if canon and ambiguous_note:
            verdict = f"本地命中「{canon}」但存在同名多版本"
            todo, basis = "待用户确认版本", ambiguous_note
        elif canon:
            verdict = f"本地已确定性命中「{canon}」（{src}）"
            todo = "已匹配"
            basis = f"时间段来自{time_src}" if time_period else ""
        elif top and top["score"] >= HIGH_CONFIDENCE:
            verdict = f"高置信候选「{top['name']}」（{top['score']:.2f}，{top['reason']}），可建议采纳"
            todo, basis = "待用户确认本地候选", f"本地相似度 {top['score']:.2f}（≥{HIGH_CONFIDENCE} 高置信）"
        elif top and top["score"] >= REVIEW_FLOOR:
            verdict = f"本地最像「{top['name']}」（{top['score']:.2f}，{top['reason']}）"
            todo, basis = "待用户确认本地候选", f"本地相似度 {top['score']:.2f}"
        else:
            verdict = "本地无高相似候选"
            todo, basis = "待联网搜索（用原名）", "需用原名联网搜"

        rows.append({
            "序号": i,
            "原名": raw,
            "清洗后": cleaned,
            "匹配状态": src,
            "命中曲目": canon or "",
            "BV号": bv_id,
            "时间段": time_period,
            "别名清洗形态": cleaned,
            "本地候选(前3)": " | ".join(f"{c['name']}({c['score']:.2f})"
                                        for c in candidates[:3]),
            "处理结果": todo,
            "依据": basis,
        })

        if not canon:
            items.append({
                "index": i,
                "raw": raw,
                "cleaned": cleaned,
                "playlist_time": playlist_time,
                "playlist_bv": playlist_bv,
                "raw_resolution": raw_res,
                "alias_form_mismatch": (raw_res["source"] != "not_found"
                                        and raw_res["canonical"] != cleaned_res["canonical"]),
                "candidates": candidates,
                "past_reviews": memory.search_past_reviews(raw, limit=3),
                "suggested_web_queries": [raw, f"{raw} 歌名", f"{raw} B站"],
                "verdict": verdict,
                "next_action": todo,
            })

    out_path = None
    if not args.no_write:
        os.makedirs(Config.PATHS["match_output"], exist_ok=True)
        out_path = os.path.join(Config.PATHS["match_output"], f"对照表_{base}.xlsx")
        pd.DataFrame(rows, columns=COLUMNS).to_excel(out_path, index=False)

    need_web = [i for i in items if i["next_action"].startswith("待联网")]
    C.ok(
        order_file=order,
        table_file=out_path,
        total=len(order_rows),
        matched=len(order_rows) - len(items),
        unmatched=len(items),
        ambiguous_versions=ambiguous_count,
        by_status=counts,
        needs_web_search=len(need_web),
        needs_user_confirm=len(items) - len(need_web),
        items=items,
        next_step=[
            f"1) 对 next_action=「待用户确认本地候选」的 {len(items) - len(need_web)} 项："
            "把候选（含库内 BV号/时间段）作为选项交用户确认。",
            f"2) 对 next_action=「待联网搜索」的 {len(need_web)} 项：**用原名**联网搜"
            "（查询词见 suggested_web_queries），把搜到的可能曲目做成选项。",
            f"3) 对「待用户确认版本」的 {ambiguous_count} 项：同名多版本，用订单里的 BV号"
            "（playlist_bv）让用户选具体哪个版本，不要静默挑一个。",
            "4) 选项里永远保留「我来给曲名」——用户手动给的名字优先，并按新曲处理。",
            "5) 用户选完 → 写 selections.json → py -3 scripts/archive.py --selections selections.json",
            "6) 重跑本工具或 scripts/match.py 验证：该写法应变成 alias 命中。",
        ],
        archive_hint={
            "tool": "scripts/archive.py",
            "selection_schema": {
                "raw": "用户原始写法（“原名”列）",
                "name": "最终标准曲名",
                "decision": "confirmed(库里已有) | new_song(新曲) | skip",
                "bv_id": "只能来自本地曲库或用户；不确定就留空",
                "time_period": "同上；剪辑区间，猜错等于剪错",
                "extra_aliases": ["其他写法（可选）"],
                "evidence": "你的依据（本地分数 / 联网出处）",
                "bv_source": "library | user | web-confirmed | none",
            },
            "note": "archive.py 会自动把「原名」与「清洗后」两种形态都写成别名，不要手写 alias 列表。"
            "items 里若带了 playlist_time/playlist_bv（订单直接给的），优先填进 time_period/bv_id。",
        },
    )


if __name__ == "__main__":
    main()
