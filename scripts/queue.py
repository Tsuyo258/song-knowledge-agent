"""导出「需要 agent 判断」的工作队列（本技能的核心入口），输出 JSON。

为什么需要它：项目的 API 识别已被砍掉，识别改由 **agent 自己**承担——
读 SQLite 拿本地证据、必要时联网查询、产出带证据的推荐选项交用户确认。
本脚本负责把判断所需的全部本地证据一次性备齐，让 agent 不必逐条摸索。

每项包含：
  * ``raw`` / ``cleaned``：原始输入与项目清洗规则下的形态
  * ``local_resolution``：别名/精确/大小写不敏感精确的确定性结果
  * ``candidates``：**按本地相似度排序的推荐候选**（含 BV号/时间段/作品/相似度/命中原因）
  * ``past_reviews``：历史上相似输入被人工怎么判过
  * ``suggested_web_queries``：建议的联网查询词
  * ``verdict`` / ``hint``：给 agent 的行动提示

注意：项目自带的 ``search_fuzzy`` 只是 SQL ``LIKE '%清洗名%'`` 子串匹配，
对「Daoko - 打上花火」这类噪声输入几乎给不出候选。本脚本改用
「序列相似度 + 字符二元组 Dice + 包含关系」复合打分，在本地就把候选排好序。

用法：
    py -3 scripts/queue.py                          # 最近一个 unknown>0 的会话
    py -3 scripts/queue.py --session 20260101_120000
    py -3 scripts/queue.py --all                    # 跨所有会话聚合（按出现频次排序）
    py -3 scripts/queue.py --status both            # unknown + 待审核一起出
    py -3 scripts/queue.py --query "Daoko - 打上花火"  # 单条查询：库里最像谁
    py -3 scripts/queue.py --top 5 --min-score 0.4
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402

# 相似度打分与"双形态解析"由 _common 提供，table.py / queue.py 共用同一套实现
from _common import (  # noqa: E402
    HIGH_CONFIDENCE,
    REVIEW_FLOOR,
    rank_candidates,
    resolve_both,
)

NAME_KEYS = ("原始输入", "original", "曲名")


# ------------------------------------------------------------------ 队列来源


def _unknown_names_from_file(path: str) -> list[str]:
    import pandas as pd  # noqa: PLC0415

    df = pd.read_excel(path)
    col = next((c for c in NAME_KEYS if c in df.columns), None)
    if col is None:
        return []
    names = []
    for value in df[col].dropna().tolist():
        text = str(value).strip()
        if text and text.lower() != "nan":
            names.append(text)
    return names


def _collect_unknowns(db, match_output_dir: str, session_id: str | None, all_sessions: bool):
    """返回 {raw: {"count": n, "sessions": [...]}}。"""
    if all_sessions:
        sessions = db.fetchall(
            "SELECT id, input_file, unknown FROM match_sessions WHERE unknown > 0 "
            "ORDER BY started_at DESC"
        )
    elif session_id:
        sessions = db.fetchall(
            "SELECT id, input_file, unknown FROM match_sessions WHERE id = ?", (session_id,)
        )
    else:
        sessions = db.fetchall(
            "SELECT id, input_file, unknown FROM match_sessions WHERE unknown > 0 "
            "ORDER BY started_at DESC LIMIT 1"
        )

    collected: dict[str, dict] = {}
    for s in sessions:
        base = os.path.splitext(os.path.basename(s.get("input_file") or ""))[0]
        path = os.path.join(match_output_dir, f"unknown_{base}.xlsx")
        if not os.path.isfile(path):
            continue
        for raw in _unknown_names_from_file(path):
            entry = collected.setdefault(raw, {"count": 0, "sessions": []})
            entry["count"] += 1
            if s["id"] not in entry["sessions"]:
                entry["sessions"].append(s["id"])
    return collected, sessions


def _pending_reviews(db, session_id: str | None, all_sessions: bool) -> list[dict]:
    if all_sessions:
        return db.fetchall(
            "SELECT * FROM reviews WHERE human_decision = 'pending' ORDER BY id DESC"
        )
    if session_id:
        return db.fetchall(
            "SELECT * FROM reviews WHERE human_decision = 'pending' AND session_id = ?",
            (session_id,),
        )
    return db.fetchall(
        "SELECT * FROM reviews WHERE human_decision = 'pending' ORDER BY id DESC LIMIT 200"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="导出需要 agent 判断的工作队列（含本地排序候选）")
    parser.add_argument("--session", default=None, help="会话 ID；省略则用最近一个 unknown>0 的会话")
    parser.add_argument("--all", action="store_true", help="跨所有会话聚合未识别项（按频次排序）")
    parser.add_argument("--status", choices=("unknown", "review", "both"), default="unknown",
                        help="要导出哪类待判断项，默认 unknown")
    parser.add_argument("--query", default=None, help="单条查询模式：只给这一条排候选")
    parser.add_argument("--top", type=int, default=8, help="每条输入返回的候选数，默认 8")
    parser.add_argument("--min-score", type=float, default=0.34, help="候选相似度下限，默认 0.34")
    parser.add_argument("--limit", type=int, default=300, help="最多导出多少条")
    parser.add_argument("--include-resolved", action="store_true",
                        help="连已被本地解析（下次会自动通过）的项也列出来")
    args = parser.parse_args()

    C.bootstrap()

    from config import Config  # noqa: PLC0415

    if not os.path.isfile(Config.PATHS["db"]):
        C.fail(
            "数据库尚未初始化（data/db/songs.db 不存在）。识别依赖本地曲库做候选排序，"
            "请先跑 scripts/migrate.py。",
            code=4,
            db_path=Config.PATHS["db"],
        )

    from src.cleaner import clean_song_name  # noqa: PLC0415
    from src.memory.memory_manager import MemoryManager  # noqa: PLC0415

    memory = MemoryManager()
    db = memory.songs.db
    songs = memory.get_all_songs()

    if not songs:
        C.fail("本地曲库为空（songs 表 0 行），无法排序候选。请先 scripts/migrate.py 导入曲库。",
               code=6, songs=0)

    # ---------------- 单条查询模式 ----------------
    if args.query:
        raw = args.query
        cleaned_res, raw_res = resolve_both(memory, raw, clean_song_name)
        C.ok(
            mode="query",
            raw=raw,
            cleaned=clean_song_name(raw),
            local_resolution=cleaned_res,
            raw_resolution=raw_res,
            note=(
                "local_resolution 用清洗后形态（与 match.py 的查法一致）；"
                "raw_resolution 用原始形态。两者不一致时，说明只学了一半的别名——"
                "补别名时要把两种形态都写上。"
            ),
            candidates=rank_candidates(raw, songs, clean_song_name, args.top, args.min_score),
            library_size=len(songs),
        )
        return

    # ---------------- 队列模式 ----------------
    items: list[dict] = []
    resolved_dropped: list[dict] = []

    if args.status in ("unknown", "both"):
        collected, sessions = _collect_unknowns(db, Config.PATHS["match_output"],
                                               args.session, args.all)
        ordered = sorted(collected.items(), key=lambda kv: (-kv[1]["count"], kv[0]))
        for raw, meta in ordered[: args.limit]:
            cleaned_res, raw_res = resolve_both(memory, raw, clean_song_name)
            # 以清洗形态为准（与 match.py 一致）：已能被自动通过的，本就不再需要判断
            if cleaned_res["source"] != "not_found" and not args.include_resolved:
                resolved_dropped.append({"raw": raw, "resolved_as": cleaned_res["canonical"],
                                         "source": cleaned_res["source"]})
                continue
            candidates = rank_candidates(raw, songs, clean_song_name, args.top, args.min_score)
            candidates = [c for c in candidates if c["name"] != cleaned_res["canonical"]]
            top = candidates[0] if candidates else None
            mismatch = (raw_res["source"] != "not_found"
                        and raw_res["canonical"] != cleaned_res["canonical"])
            items.append({
                "kind": "unknown",
                "raw": raw,
                "cleaned": clean_song_name(raw),
                "occurrences": meta["count"],
                "sessions": meta["sessions"],
                "local_resolution": cleaned_res,
                "raw_resolution": raw_res,
                "alias_form_mismatch": mismatch,
                "candidates": candidates,
                "past_reviews": memory.search_past_reviews(raw, limit=3),
                "suggested_web_queries": [raw, f"{raw} 歌名", f"{raw} B站"],
                "verdict": (
                    f"本地确定性命中「{cleaned_res['canonical']}」（{cleaned_res['source']}）"
                    "——补别名即可，无需联网。"
                    if cleaned_res["canonical"] else
                    (f"高置信候选「{top['name']}」（{top['score']:.2f}，{top['reason']}），可建议采纳。"
                     if top and top["score"] >= HIGH_CONFIDENCE else
                     f"本地最像「{top['name']}」（{top['score']:.2f}，{top['reason']}）——先向用户确认这一项。"
                     if top and top["score"] >= REVIEW_FLOOR else
                     "本地无高相似候选——先联网搜可能的歌，再把选项交给用户。")
                ),
            })

    if args.status in ("review", "both"):
        for row in _pending_reviews(db, args.session, args.all)[: args.limit]:
            original = row.get("original_query", "")
            candidates = rank_candidates(original, songs, clean_song_name, args.top, args.min_score)
            items.append({
                "kind": "review",
                "review_id": row.get("id"),
                "session_id": row.get("session_id"),
                "raw": original,
                "cleaned": clean_song_name(original),
                "occurrences": 1,
                "project_ai_suggestion": {
                    "match": row.get("suggested_match", ""),
                    "confidence": row.get("ai_confidence"),
                    "reason": row.get("ai_reason", ""),
                },
                "candidates": candidates,
                "past_reviews": memory.search_past_reviews(original, limit=3),
                "suggested_web_queries": [original, f"{original} 歌名"],
                "verdict": "原项目 API 给过建议，但该路径已不再使用——请用本地候选 + 联网结果重新判断。",
            })

    if not items:
        C.ok(
            items=[],
            resolved_no_longer_needed=resolved_dropped,
            message="没有待 agent 判断的条目：未知项都已被本地解析（多半是刚归档过），或还没跑过 scripts/match.py。",
            hint="用 scripts/match.py 重跑一遍即可让它们自动通过；用 --include-resolved 可查看被跳过的项。",
        )
        return

    high = [i for i in items if i["candidates"] and i["candidates"][0]["score"] >= REVIEW_FLOOR]
    C.ok(
        library_size=len(songs),
        total=len(items),
        with_local_high_similarity=len(high),
        need_web_lookup=len([i for i in items if not i["candidates"] or i["candidates"][0]["score"] < REVIEW_FLOOR]),
        resolved_no_longer_needed=resolved_dropped,
        items=items,
        how_to_proceed=[
            "1) 本地已确定性命中的（local_resolution.source != not_found）→ 直接归档，不用问。",
            f"2) 本地高相似（≥{REVIEW_FLOOR}）→ 把候选作为选项交用户确认（选项里已带库内 BV号/时间段）；"
            f"≥{HIGH_CONFIDENCE} 的候选可合并成一次多选批量确认。",
            "3) 本地无高相似 → **先联网搜可能的歌**（查询词见 suggested_web_queries），"
            "把搜到的候选连同依据一起交用户选；不要直接问用户「这是什么歌」。",
            "4) 用户选完 → 把选择写成 selections.json 交给 scripts/archive.py 一次归档（别名自动派生）。",
            "5) 重跑 scripts/match.py 验证自动通过数上升。",
        ],
        hard_rules=[
            "绝不编造 BV号/时间段：只能来自本地曲库记录或用户明确提供；"
            "联网看到的 BV号 要标 bv_source=web-confirmed，并在选项里说明未复核。",
            "别名两种形态（原始写法 + 清洗后写法）必须都写——archive.py 会自动派生，不要手写成 alias 列表。",
            "联网查不到就如实说查不到并请用户给标准曲名，不要猜。",
            "alias_form_mismatch=true 表示原始形态能命中而清洗形态不能（或反之）：只学了一半的别名，"
            "归档时会把两种形态补齐。",
        ],
        write_back_contract={
            "选完归档 → archive.py": [
                {"raw": "用户原始写法", "name": "标准曲名",
                 "decision": "confirmed（库里已有）| new_song（新曲）| skip",
                 "bv_id": "（库里已有就用库里的）", "time_period": "0:15-1:20",
                 "extra_aliases": ["其他写法"], "evidence": "本地候选 0.84 / web: …",
                 "bv_source": "library|user|web-confirmed", "session_id": "…"},
            ],
            "待审核项 → review_apply": [
                {"review_id": 12, "original": "用户原始写法", "decision": "edited",
                 "corrected_name": "标准曲名"},
            ],
        },
        decision_contract={
            "approved": "接受本地/联网给出的建议（original 与建议不同时会学成别名）",
            "edited": "不完全正确，必须同时给出 corrected_name（会把 original 学为它的别名）",
            "rejected": "建议错误且无法确定正确曲名（不学习别名）",
            "skipped": "本轮跳过（不写任何决策，保持 pending）",
        },
    )


if __name__ == "__main__":
    main()
