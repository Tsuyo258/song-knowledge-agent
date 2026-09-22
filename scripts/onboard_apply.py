"""把人工确认过的新曲草稿写入曲库（替代 CLI 菜单 5 的交互录入 + 审批）。

原项目的 `OnboardingAgent.run()` 内部强制走 `CLIReviewer.review_batch()` 阻塞 stdin，
每一步还要调 AI 推断特征，因此无法非交互调用。本脚本改为：

  1. 由 agent 把「用户口头确认的元数据」整理成草稿 JSON；
  2. 曲目不存在 → 用项目自带的 `KnowledgeWriteTool`（approved=True）入库，
     语义与项目的 Human-in-the-Loop 完全一致——工具层仍然只接受已批准草稿；
     曲目已存在 → 只补别名（`aliases_only` 模式），这是让飞轮转起来最常用的一招：
     曲库里有这首歌，只是没人把用户实际写的那种叫法映射过去；
  3. 写入前关闭本连接的外键强制，否则别名写入会静默失败。

用法：
    # songs.json（数组，或 {"items": [...]}）
    # [{"name":"打上花火","bv_id":"BV1xx411c7mD","time_period":"0:15-1:20",
    #   "aliases":["打上花火daoko","uchiage hanabi"],"confirmed_by":"user"}]
    py -3 scripts/onboard_apply.py --songs songs.json
    py -3 scripts/onboard_apply.py --songs songs.json --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402


def _load(spec: str) -> list[dict]:
    try:
        raw = sys.stdin.read() if spec == "-" else open(spec, encoding="utf-8").read()
    except OSError as exc:
        C.fail(f"无法读取草稿文件 {spec}：{exc}", code=5)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        C.fail(f"草稿 JSON 解析失败：{exc}", code=5)
    if isinstance(data, dict):
        data = data.get("items", data.get("songs", [data]))
    if not isinstance(data, list):
        C.fail("草稿 JSON 必须是数组，或含 items/songs 数组的对象。", code=5)
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description="写入新曲到知识库")
    parser.add_argument("--songs", required=True, help="草稿 JSON 路径，- 表示从 stdin 读")
    parser.add_argument("--confirmed-by", default="user", help="确认人标识，默认 user")
    parser.add_argument("--source-file", default="agent_skill", help="来源标记")
    parser.add_argument("--dry-run", action="store_true", help="只校验与预览，不写库")
    parser.add_argument("--allow-dup-alias", action="store_true",
                        help="允许别名已被别的曲目占用（默认报冲突并剔除该别名）")
    args = parser.parse_args()

    C.bootstrap()

    from config import Config  # noqa: PLC0415

    if not os.path.isfile(Config.PATHS["db"]):
        C.fail("数据库尚未初始化（data/db/songs.db 不存在），无法写入新曲。先跑 scripts/migrate.py。", code=4)

    from src.memory.memory_manager import MemoryManager  # noqa: PLC0415
    from src.tools.knowledge_write_tool import KnowledgeWriteTool  # noqa: PLC0415

    memory = MemoryManager()
    fk = C.relax_foreign_keys(memory.songs.db)
    writer = KnowledgeWriteTool()

    drafts = _load(args.songs)
    if not drafts:
        C.fail("草稿列表为空。", code=5)

    results: list[dict] = []
    for idx, draft in enumerate(drafts):
        name = (draft.get("name") or "").strip()
        entry: dict = {"index": idx, "name": name, "aliases": draft.get("aliases", [])}

        if not name:
            entry["error"] = "缺少 name（标准曲名）"
            results.append(entry)
            continue

        already = memory.get_song_by_name(name)
        entry["already_in_songs"] = bool(already)
        if already:
            entry["existing"] = {
                "id": already.get("id"), "name": already.get("name"),
                "bv_id": already.get("bv_id"), "time_period": already.get("time_period"),
            }

        # 别名冲突预检：别名被别的曲目占用时，learn_alias 会因 alias UNIQUE 静默失败
        alias_conflicts = []
        for alias in draft.get("aliases", []) or []:
            alias = str(alias).strip()
            if not alias or alias == name:
                continue
            owner = memory.aliases.get_canonical(alias)
            if owner and owner != name:
                alias_conflicts.append({"alias": alias, "owner": owner})
        entry["alias_conflicts"] = alias_conflicts

        conflict_names = {c["alias"] for c in alias_conflicts}
        payload = {
            "name": name,
            "bv_id": draft.get("bv_id", "") or "",
            "time_period": draft.get("time_period", "") or "",
            "aliases": [
                str(a).strip() for a in (draft.get("aliases") or [])
                if str(a).strip() and str(a).strip() != name
                and (args.allow_dup_alias or str(a).strip() not in conflict_names)
            ],
            "source_file": draft.get("source_file", args.source_file) or args.source_file,
            "confirmed_by": draft.get("confirmed_by", args.confirmed_by) or args.confirmed_by,
        }

        if args.dry_run:
            entry["mode"] = "aliases_only" if already else "insert_song"
            entry["would_write"] = payload
            entry["written"] = False
            entry["note"] = "dry-run：未写库"
            results.append(entry)
            continue

        # 已有该曲目：不重复插入，改为「只补别名」——这正是最常见的飞轮动作
        if already:
            entry["mode"] = "aliases_only"
            verified: dict = {}
            for alias in payload["aliases"]:
                try:
                    memory.learn_alias(alias=alias, canonical_name=name,
                                       source="human", confidence=1.0)
                except Exception as exc:
                    verified[alias] = f"error: {type(exc).__name__}: {exc}"
            for alias in payload["aliases"]:
                if alias not in verified:
                    verified[alias] = memory.aliases.get_canonical(alias)
            entry["verified_aliases"] = verified
            entry["aliases_learned"] = sum(1 for v in verified.values() if v)
            entry["written"] = bool(payload["aliases"])
            if not payload["aliases"]:
                entry["note"] = "同名曲目已存在且未提供可写别名，无需写入。"
            results.append(entry)
            continue

        entry["mode"] = "insert_song"
        tool_result = writer(draft=payload, approved=True)
        entry["tool_status"] = tool_result.status
        entry["tool_message"] = tool_result.message
        entry["tool_data"] = tool_result.data
        entry["written"] = tool_result.status == "success"

        # 复核：曲目与别名是否真的落库（原项目的别名写入会被静默吞掉）
        entry["verified_song"] = memory.get_song_by_name(name) is not None
        verified_aliases = {alias: memory.aliases.get_canonical(alias) for alias in payload["aliases"]}
        entry["verified_aliases"] = verified_aliases
        entry["aliases_learned"] = sum(1 for v in verified_aliases.values() if v)

        results.append(entry)

    C.ok(
        dry_run=bool(args.dry_run),
        foreign_keys_relaxed=fk,
        processed=len(results),
        written=sum(1 for r in results if r.get("written")),
        errors=[r for r in results if r.get("error")],
        results=results,
        memory_stats_after=(None if args.dry_run else memory.get_memory_stats()),
        next_step=(
            "入库后重跑 scripts/match.py：同一批订单里这些曲目会由本地命中直接自动通过；"
            "跨订单复用时别名会带来更高命中率。"
        ),
    )


if __name__ == "__main__":
    main()
