"""归档：把「不知道是什么歌」的输入一次性落库（第 2 层识别的收尾动作）。

场景：`queue.py` 给出待判断项，本地没有高相似候选 → agent 联网搜出可能曲目 →
交用户选择 → **选完即归档**（不再多问一轮）。

本脚本存在的意义是让归档**不依赖 agent 手写细节**：
  * 别名自动派生：同时写入「用户原始写法」与「项目清洗后形态」（两者是不同的键，
    手写极易漏掉一个，漏了就下次照旧 unknown）；
  * 溯源留痕：写入 `songs.source_file`（library/user/web-confirmed）与 `confirmed_by`，
    并在 `reviews` 里留一条决策记录 —— 之后 `queue.py` 的 `past_reviews` 会把它
    作为"这个写法以前被判成了什么"反馈给下一轮识别；
  * 一条命令批量归档，避免每条一次调用。

三种决策：
  * ``confirmed``  —— 用户确认这就是库里的某首歌（补别名，不改曲目）
  * ``new_song``   —— 确认是新曲（插曲目 + 学别名）
  * ``skip``       —— 本轮不处理（不写任何东西）

用法：
    # selections.json（数组，或 {"items": [...]}）
    # [{"raw":"打上花火（daoko）","name":"打上花火","decision":"confirmed",
    #   "bv_id":"BV1xx411c7mD","time_period":"0:15-1:20",
    #   "evidence":"web: 网易云+巴哈 核对为 DAOKO 原曲","bv_source":"web-confirmed"},
    #  {"raw":"完全不存在的曲子xyz","name":"完全不存在的曲子XYZ","decision":"new_song",
    #   "extra_aliases":["xyz不存在曲"],"evidence":"联网确认","session_id":"20260101_120000"}]
    py -3 scripts/archive.py --selections selections.json
    py -3 scripts/archive.py --selections selections.json --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402

DECISIONS = ("confirmed", "new_song", "skip")
BV_SOURCES = ("library", "user", "web-confirmed", "none")


def _load(spec: str) -> list[dict]:
    try:
        raw = sys.stdin.read() if spec == "-" else open(spec, encoding="utf-8").read()
    except OSError as exc:
        C.fail(f"无法读取选择文件 {spec}：{exc}", code=5)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        C.fail(f"选择 JSON 解析失败：{exc}", code=5)
    if isinstance(data, dict):
        data = data.get("items", data.get("selections", [data]))
    if not isinstance(data, list):
        C.fail("选择 JSON 必须是数组，或含 items/selections 数组的对象。", code=5)
    return data


def _derive_aliases(raw: str, name: str, extra: list[str], clean) -> list[str]:
    """从原始写法派生要写入的别名：原始形态 + 清洗形态 + 附加写法（各自再带清洗形态）。

    关键：清洗会删掉空格、全角标点、连字符，所以 `打上花火（daoko）` 与 `打上花火daoko`
    是**两个不同的键**，必须都写。而且 `SongMatchingAgent._match_one_song`（第 168 行）
    查别名用的是**清洗后**的形态，因此清洗形态那条才是让下次自动通过的关键。

    去重按**字面量**做（不是按清洗结果做）——按清洗结果去重会把两个必须都写的形态
    合成一个，那正是"别名写了却还是 unknown"的成因。
    """
    candidates: list[str] = []
    for value in [raw, *(extra or [])]:
        if not isinstance(value, str):
            continue
        text = value.strip()
        if not text:
            continue
        candidates.append(text)
        cleaned = clean(text)
        if cleaned and cleaned != text:
            candidates.append(cleaned)

    name_clean = clean(name)
    out: list[str] = []
    seen: set[str] = set()
    for alias in candidates:
        if alias in seen:
            continue
        seen.add(alias)
        # 跳过会退化成"自己指向自己"的形态（别名与标准名清洗后相同，精确匹配本来就能命中）
        if not clean(alias) or clean(alias) == name_clean:
            continue
        out.append(alias)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="归档：把识别结果一次写入曲库（别名自动派生）")
    parser.add_argument("--selections", required=True, help="选择 JSON 路径，- 表示从 stdin 读")
    parser.add_argument("--reviewer", default="agent_web+user", help="留痕用的审核人标识")
    parser.add_argument("--dry-run", action="store_true", help="只校验与预览，不写库")
    parser.add_argument("--allow-dup-alias", action="store_true",
                        help="允许别名已被别的曲目占用（默认剔除该别名并告警）")
    args = parser.parse_args()

    C.bootstrap()

    from config import Config  # noqa: PLC0415

    if not os.path.isfile(Config.PATHS["db"]):
        C.fail("数据库尚未初始化（data/db/songs.db 不存在）。先跑 scripts/migrate.py。", code=4)

    from src.cleaner import clean_song_name  # noqa: PLC0415
    from src.memory.memory_manager import MemoryManager  # noqa: PLC0415
    from src.tools.knowledge_write_tool import KnowledgeWriteTool  # noqa: PLC0415

    memory = MemoryManager()
    fk = C.relax_foreign_keys(memory.songs.db)
    writer = KnowledgeWriteTool()

    selections = _load(args.selections)
    if not selections:
        C.fail("选择列表为空。", code=5)

    results: list[dict] = []
    for idx, item in enumerate(selections):
        raw = (item.get("raw") or "").strip()
        name = (item.get("name") or "").strip()
        decision = (item.get("decision") or "confirmed").strip().lower()
        entry: dict = {"index": idx, "raw": raw, "name": name, "decision": decision}

        if decision not in DECISIONS:
            entry["error"] = f"decision 必须是 {DECISIONS} 之一"
            results.append(entry)
            continue
        if not raw:
            entry["error"] = "缺少 raw（用户原始写法）"
            results.append(entry)
            continue
        if decision == "skip":
            entry["written"] = False
            entry["note"] = "跳过：不写任何东西"
            results.append(entry)
            continue
        if not name:
            entry["error"] = "缺少 name（最终确定的标准曲名）"
            results.append(entry)
            continue

        aliases = _derive_aliases(raw, name, item.get("extra_aliases") or [], clean_song_name)
        entry["cleaned"] = clean_song_name(raw)
        entry["aliases_to_write"] = aliases

        already = memory.get_song_by_name(name)
        exists = bool(already)
        if decision == "confirmed" and not exists:
            entry["warning"] = (
                f"决策是 confirmed（认为库里已有），但 songs 表里没有「{name}」。"
                "请改用 decision=new_song 重新归档，否则只会在别名表里造出一条悬空映射。"
            )
            entry["written"] = False
            results.append(entry)
            continue
        entry["song_exists"] = exists

        # 别名冲突预检：别名被别的曲目占用时 learn_alias 会静默失败（alias 列 UNIQUE）
        conflicts = []
        for alias in aliases:
            owner = memory.aliases.get_canonical(alias)
            if owner and owner != name:
                conflicts.append({"alias": alias, "owner": owner})
        entry["alias_conflicts"] = conflicts
        conflict_keys = {c["alias"] for c in conflicts}
        writable = [a for a in aliases
                    if args.allow_dup_alias or a not in conflict_keys]
        # 已被本曲目占用的别名无需重写，但要如实报告
        def _owner(alias: str) -> str | None:
            return memory.aliases.get_canonical(alias)

        already_mapped = {a: _owner(a) for a in writable
                          if (_owner(a) or "").lower() == name.lower()}
        entry["aliases_already_mapped"] = already_mapped
        to_learn = [a for a in writable if a not in already_mapped]

        # 溯源：BV号 来自哪里必须记下来，避免"联网看到的"被当成"核实过的"
        bv_source = (item.get("bv_source") or "").strip().lower()
        if bv_source and bv_source not in BV_SOURCES:
            entry["warning_bv_source"] = f"bv_source 取值应为 {BV_SOURCES}，已按原样记录"
        provenance = item.get("source_file") or (
            "agent_skill" if bv_source in ("", "library") else f"agent_skill:{bv_source}"
        )

        if args.dry_run:
            entry["mode"] = "aliases_only" if exists else "insert_song"
            entry["would_write"] = {
                "learn_aliases": to_learn,
                "insert_song": None if exists else {
                    "name": name, "bv_id": item.get("bv_id", ""),
                    "time_period": item.get("time_period", ""),
                    "source_file": provenance, "confirmed_by": "user",
                },
                "review_row": {
                    "original_query": raw, "suggested_match": name,
                    "ai_reason": item.get("evidence", ""),
                },
            }
            entry["written"] = False
            entry["note"] = "dry-run：未写库"
            results.append(entry)
            continue

        # ---------- 1. 曲目：已存在则跳过，否则新建 ----------
        song_id = already.get("id") if exists else None
        if not exists:
            draft = {
                "name": name,
                "bv_id": item.get("bv_id", "") or "",
                "time_period": item.get("time_period", "") or "",
                "aliases": to_learn,
                "source_file": provenance,
                "confirmed_by": "user",
            }
            tool_result = writer(draft=draft, approved=True)
            entry["tool_status"] = tool_result.status
            entry["tool_message"] = tool_result.message
            if tool_result.status != "success":
                entry["error"] = f"入库失败：{tool_result.message}"
                entry["written"] = False
                results.append(entry)
                continue
            song_id = (tool_result.data or {}).get("song_id")
            entry["mode"] = "insert_song"
            # 工具不写这三个元数据列，联网/用户给到就补上（只补刚建的这一行）
            enrich = {k: item[k] for k in ("source_work", "style_tags", "bpm_range")
                      if item.get(k)}
            if enrich and song_id is not None:
                try:
                    memory.songs.update(song_id, enrich)
                    entry["enriched"] = enrich
                except Exception as exc:
                    entry["enrich_error"] = f"{type(exc).__name__}: {exc}"
            to_learn = []  # KnowledgeWriteTool 已把别名一起写了
        else:
            entry["mode"] = "aliases_only"
            for alias in to_learn:
                try:
                    memory.learn_alias(alias=alias, canonical_name=name,
                                       source="human", confidence=1.0)
                except Exception as exc:
                    entry["learn_error"] = f"{type(exc).__name__}: {exc}"

        # ---------- 2. 留痕：reviews 里记一条决策（供之后的 past_reviews 复用）----------
        proposed = (item.get("agent_proposed") or "").strip()
        human_decision = "edited" if (proposed and proposed != name) else "approved"
        try:
            review_id = memory.reviews.record_decision(
                original_query=raw,
                suggested_match=proposed or name,
                ai_confidence=float(item.get("confidence") or 1.0),
                human_decision=human_decision,
                human_correction="" if human_decision == "approved" else name,
                ai_reason=item.get("evidence", "") or "",
                reviewer=args.reviewer,
                session_id=item.get("session_id", "") or "",
            )
            entry["review_id"] = review_id
        except Exception as exc:
            entry["review_error"] = f"{type(exc).__name__}: {exc}"

        # ---------- 3. 复核：别名是否真的写进去了（原项目此处会静默失败）----------
        verified = {a: memory.aliases.get_canonical(a) for a in aliases}
        entry["verified_aliases"] = verified
        entry["aliases_learned"] = sum(
            1 for a, v in verified.items() if (v or "").lower() == name.lower())
        entry["aliases_total"] = len(aliases)
        entry["song_id"] = song_id
        entry["written"] = True
        if entry["aliases_learned"] < entry["aliases_total"]:
            missing = [a for a, v in verified.items()
                       if (v or "").lower() != name.lower()]
            entry["alias_warning"] = f"以下别名未生效：{missing}（可能被别的曲目占用）"
        results.append(entry)

    stats_after = None if args.dry_run else memory.get_memory_stats()

    C.ok(
        dry_run=bool(args.dry_run),
        foreign_keys_relaxed=fk,
        processed=len(results),
        written=sum(1 for r in results if r.get("written")),
        inserted=sum(1 for r in results if r.get("mode") == "insert_song"),
        aliases_only=sum(1 for r in results if r.get("mode") == "aliases_only"),
        skipped=sum(1 for r in results if r["decision"] == "skip"),
        errors=[r for r in results if r.get("error")],
        results=results,
        memory_stats_after=stats_after,
        next_step=(
            "归档完成后重跑 scripts/match.py：同一批订单里这些曲目会直接本地命中；"
            "之后再遇到同样的写法，queue.py 的 past_reviews 也会给出「上次判成了什么」。"
        ),
    )


if __name__ == "__main__":
    main()
