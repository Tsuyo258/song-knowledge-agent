"""把人工审核决策写回知识库（替代 CLI 菜单 4 的交互界面）。

写入语义与项目自带的 main.py 菜单 4 **完全一致**：
  * `MemoryManager.record_review(...)` 新增一条带决策的 reviews 行，并在
    approved/edited 时学习别名（Agent Flywheel 的核心动作）；
  * 同一条 pending 行再被 `reviews.update(...)` 标记成最终决策。
  （因此一次审核会在 reviews 里留下「新增行 + 被更新的原 pending 行」两行，
    这是原项目自身的行为，这里刻意保持一致，便于与 CLI 结果对齐。）

注意：写入前会把**本连接**的外键强制关掉，否则别名写入会因原 schema 的
`aliases.canonical_name → songs(name)` 外键指向非唯一列而报
`foreign key mismatch` 并被静默吞掉（详见 references/troubleshooting.md）。

用法：
    # 决策文件格式（数组，或 {"items": [...]}）
    # [{"review_id": 12, "original": "打上花火", "decision": "approved"},
    #  {"review_id": 13, "original": "アイドル", "decision": "edited", "corrected_name": "偶像"}]
    py -3 scripts/review_apply.py --decisions decisions.json
    Get-Content decisions.json -Raw | py -3 scripts/review_apply.py --decisions -
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402

VALID = ("approved", "edited", "rejected", "skipped")


def _load_decisions(spec: str) -> list[dict]:
    try:
        raw = sys.stdin.read() if spec == "-" else open(spec, encoding="utf-8").read()
    except OSError as exc:
        C.fail(f"无法读取决策文件 {spec}：{exc}", code=5)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        C.fail(f"决策 JSON 解析失败：{exc}", code=5)
    if isinstance(data, dict):
        data = data.get("items", data.get("decisions", []))
    if not isinstance(data, list):
        C.fail("决策 JSON 必须是数组，或含 items/decisions 数组的对象。", code=5)
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description="写回人工审核决策")
    parser.add_argument("--decisions", required=True, help="决策 JSON 路径，- 表示从 stdin 读")
    parser.add_argument("--reviewer", default="agent_skill", help="审核人标识，默认 agent_skill")
    parser.add_argument("--learn-alias-anyway", action="store_true",
                        help="即使标准曲名不在 songs 表里也学习别名（默认跳过并告警）")
    parser.add_argument("--dry-run", action="store_true", help="只校验与预览，不写库")
    args = parser.parse_args()

    C.bootstrap()

    from config import Config  # noqa: PLC0415

    if not os.path.isfile(Config.PATHS["db"]):
        C.fail("数据库尚未初始化（data/db/songs.db 不存在），无法写回审核结果。", code=4)

    from src.memory.memory_manager import MemoryManager  # noqa: PLC0415

    memory = MemoryManager()
    fk = C.relax_foreign_keys(memory.songs.db)

    decisions = _load_decisions(args.decisions)
    if not decisions:
        C.fail("决策列表为空。", code=5)

    results: list[dict] = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for idx, item in enumerate(decisions):
        original = (item.get("original") or "").strip()
        decision = (item.get("decision") or "").strip().lower()
        corrected = (item.get("corrected_name") or "").strip()
        review_id = item.get("review_id")

        entry: dict = {"index": idx, "review_id": review_id, "original": original, "decision": decision}

        if not original:
            entry["error"] = "缺少 original"
            results.append(entry)
            continue
        if decision not in VALID:
            entry["error"] = f"decision 必须是 {VALID} 之一"
            results.append(entry)
            continue
        if decision == "edited" and not corrected:
            entry["error"] = "decision=edited 必须提供 corrected_name"
            results.append(entry)
            continue
        if decision == "skipped":
            entry["written"] = False
            entry["note"] = "跳过：不写任何决策，该条保持 pending"
            results.append(entry)
            continue

        # 该决策理论上会学习的别名
        alias_target = None
        if decision == "edited":
            alias_target = corrected
        elif decision == "approved":
            suggested = (item.get("suggested_match") or "").strip()
            if suggested and suggested.lower() != original.lower():
                alias_target = suggested

        canonical_ok = memory.songs.exists(alias_target) if alias_target else True
        entry["alias_target"] = alias_target
        entry["canonical_in_songs"] = canonical_ok if alias_target else None

        if args.dry_run:
            entry["written"] = False
            entry["note"] = "dry-run：未写库"
            results.append(entry)
            continue

        # 1) 与 main.py 菜单 4 一致：新增带决策的 reviews 行（内部含别名学习）
        if alias_target and (canonical_ok or args.learn_alias_anyway):
            new_id = memory.record_review(
                original_query=original,
                suggested_match=(item.get("suggested_match") or "").strip(),
                ai_confidence=float(item.get("ai_confidence") or 0.0),
                human_decision=decision,
                human_correction=corrected,
                ai_reason=item.get("ai_reason", "") or "",
                reviewer=args.reviewer,
                session_id=item.get("session_id", "") or "",
            )
        else:
            # 无别名可学时直接写决策行，避免 learn_alias 抛错中断
            new_id = memory.reviews.record_decision(
                original_query=original,
                suggested_match=(item.get("suggested_match") or "").strip(),
                ai_confidence=float(item.get("ai_confidence") or 0.0),
                human_decision=decision,
                human_correction=corrected,
                ai_reason=item.get("ai_reason", "") or "",
                reviewer=args.reviewer,
                session_id=item.get("session_id", "") or "",
            )
            if alias_target and not canonical_ok and not args.learn_alias_anyway:
                entry["alias_skipped"] = (
                    f"标准曲名「{alias_target}」不在 songs 表里，已跳过别名学习；"
                    "请先用 scripts/onboard_apply.py 把该曲入库，或加 --learn-alias-anyway。"
                )

        entry["new_review_id"] = new_id

        # 2) 把原 pending 行标记为最终决策
        if review_id is not None:
            entry["pending_row_updated"] = bool(memory.reviews.update(review_id, {
                "human_decision": decision,
                "human_correction": corrected,
                "reviewer": args.reviewer,
                "reviewed_at": now,
            }))
        else:
            entry["pending_row_updated"] = False

        # 3) 复核别名是否真的写进去了（原项目会静默吞掉失败，必须实际回查）
        if alias_target:
            canonical_now = memory.aliases.get_canonical(original)
            entry["alias_learned"] = (canonical_now or "").lower() == alias_target.lower()
            entry["alias_lookup_after"] = canonical_now
            if not entry["alias_learned"] and not entry.get("alias_skipped"):
                entry["alias_warning"] = (
                    "别名未能写入。原项目 alias_memory 会静默吞掉异常；"
                    "若出现本字段，请跑 scripts/doctor.py 检查数据库可写性。"
                )

        entry["written"] = True
        results.append(entry)

    C.ok(
        dry_run=bool(args.dry_run),
        foreign_keys_relaxed=fk,
        processed=len(results),
        written=sum(1 for r in results if r.get("written")),
        errors=[r for r in results if r.get("error")],
        results=results,
        memory_stats_after=(None if args.dry_run else memory.get_memory_stats()),
        next_step="跑 scripts/stats.py 查看审核统计与别名增长；别名命中率提升后同一批订单会自动通过。",
    )


if __name__ == "__main__":
    main()
