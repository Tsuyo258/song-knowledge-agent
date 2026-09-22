"""执行本地匹配（等价 CLI 菜单 3），完全非交互、**默认不调用任何 API**。

识别分两层：
  * 本脚本 = 第 1 层「确定性命中」：别名表 → 精确 → 大小写不敏感精确。
    命中的自动通过并写 xlsx；未命中的落入 unknown 清单。
  * **第 2 层由 agent 承担**（原项目的 Deepseek API 路径已被砍掉）：
    agent 跑 scripts/queue.py 拿本地排序候选 + 历史审核参考，
    必要时联网查询，产出推荐选项交用户确认，再写回曲库。
    因此本脚本跑完通常还有 unknown —— 那不是失败，是本层设计如此。

`--use-project-ai` 可重新启用项目自带的 API 兜底（需要 DEEPSEEK_API_KEY）；
默认关闭，因为该路径失败时会被 BaseAgent 静默吞成空结果。

产出（data/match_output/，与 CLI 完全一致）：
    v2: matched_auto_{base}.xlsx / doubt_review_{base}.xlsx / unknown_{base}.xlsx
    v1: matched_{base}.xlsx / doubt_{base}.xlsx

用法：
    py -3 scripts/match.py --file "data/raw/9.29.xlsx"
    py -3 scripts/match.py --file ... --limit 5            # 冒烟测试：只跑前 5 首
    py -3 scripts/match.py --file ... --use-project-ai     # 可选：启用项目自带 API 兜底
    py -3 scripts/match.py --file ... --mode v1
"""
from __future__ import annotations

import argparse
import glob
import os
import sys
import tempfile
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402


def _resolve_input(explicit: str | None, raw_dir: str) -> tuple[str, str]:
    """返回 (绝对路径, 说明)。未显式指定时，若 raw 目录恰好只有一个 xlsx 就自动选用。"""
    if explicit:
        path = os.path.abspath(explicit)
        if not os.path.isfile(path):
            C.fail(f"输入文件不存在：{path}", code=5)
        if not path.lower().endswith(".xlsx"):
            C.fail(f"只支持 .xlsx 输入（当前项目全部读取链路都是 openpyxl）：{path}", code=5)
        return path, "显式指定"

    candidates = sorted(glob.glob(os.path.join(raw_dir, "*.xlsx")))
    if not candidates:
        C.fail(
            f"{raw_dir} 里没有 .xlsx 订单文件。请把订单表放入该目录，或用 --file 指定任意路径的 xlsx。",
            code=5,
            raw_dir=raw_dir,
        )
    if len(candidates) > 1:
        C.fail(
            "raw 目录里有多个 xlsx，无法自动判断用哪个，请用 --file 指定。",
            code=5,
            candidates=candidates,
        )
    return candidates[0], "raw 目录唯一文件，自动选用"


def _make_limited_copy(src: str, limit: int) -> str:
    """按前 N 行生成临时输入文件（冒烟测试用）。只读第一列，与生产代码口径一致。"""
    import pandas as pd  # noqa: PLC0415

    df = pd.read_excel(src)
    sliced = df.head(limit)
    tmpdir = tempfile.mkdtemp(prefix="song_agent_smoke_")
    out = os.path.join(tmpdir, os.path.basename(src))
    sliced.to_excel(out, index=False)
    return out


def _outputs_for(base: str, match_output_dir: str, mode: str) -> dict:
    patterns = (
        {"matched": f"matched_auto_{base}.xlsx", "review": f"doubt_review_{base}.xlsx",
         "unknown": f"unknown_{base}.xlsx"}
        if mode == "v2"
        else {"matched": f"matched_{base}.xlsx", "doubt": f"doubt_{base}.xlsx"}
    )
    found = {}
    for key, name in patterns.items():
        path = os.path.join(match_output_dir, name)
        found[key] = path if os.path.isfile(path) else None
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="执行曲名匹配（v1/v2 非交互）")
    parser.add_argument("--file", default=None, help="订单 xlsx 路径；省略则尝试自动选用 raw 目录中的唯一文件")
    parser.add_argument("--mode", choices=("v2", "v1"), default="v2", help="匹配引擎，默认 v2")
    parser.add_argument("--session", default=None, help="会话 ID，默认当前时间戳")
    parser.add_argument("--offline", action="store_true",
                        help="（已废弃，现为默认行为）保留仅为兼容旧命令")
    parser.add_argument("--use-project-ai", action="store_true",
                        help="启用项目自带的 Deepseek API 兜底（需 API Key；默认关闭）")
    parser.add_argument("--limit", type=int, default=None, help="只处理前 N 首（冒烟测试）")
    parser.add_argument("--force", action="store_true", help="知识库为空时也继续（默认直接报错阻止）")
    args = parser.parse_args()

    C.bootstrap()

    from config import Config  # noqa: PLC0415

    if not os.path.isfile(Config.PATHS["db"]):
        C.fail(
            "数据库尚未初始化（data/db/songs.db 不存在）。v2 匹配的知识库来自 SQLite 的 songs 表，"
            "请先跑 scripts/migrate.py（Excel → SQLite），否则所有曲目都会走 AI 并几乎全判 unknown。",
            code=4,
            db_path=Config.PATHS["db"],
        )

    from src.memory.memory_manager import MemoryManager  # noqa: PLC0415

    memory = MemoryManager()
    song_count = len(memory.get_all_songs())
    if song_count == 0 and not args.force:
        C.fail(
            "SQLite songs 表为空：本地匹配无处可查，继续跑只会把每首歌送去 AI（花钱且大概率全 unknown）。"
            "请先跑 scripts/migrate.py 导入曲库，确认要强行继续请加 --force。",
            code=6,
            songs=0,
        )

    input_path, how = _resolve_input(args.file, Config.PATHS["raw"])
    session_id = args.session or datetime.now().strftime("%Y%m%d_%H%M%S")
    base = os.path.splitext(os.path.basename(input_path))[0]

    if args.limit:
        input_path = _make_limited_copy(input_path, args.limit)
        how += f"（冒烟测试：仅前 {args.limit} 首）"

    if args.mode == "v2":
        use_project_ai = bool(args.use_project_ai)
        if use_project_ai:
            C.require_api_key("项目自带 API 兜底（--use-project-ai）")
        else:
            C.warn("本地模式：未命中的曲目会落入 unknown 清单，交由 agent 用 scripts/queue.py 判断。")
        if args.offline:
            C.warn("--offline 已废弃：现在默认就是纯本地，该参数不再有任何作用。")

        from src.agent.song_matching_agent import SongMatchingAgent  # noqa: PLC0415

        agent = SongMatchingAgent()
        if not use_project_ai:
            # 短路项目 API 分支：避免它失败时被 BaseAgent 静默吞成空结果
            agent.ai_client.match_song = (  # type: ignore[method-assign]
                lambda query, candidates, history_context=None: {
                    "match": "NOT_FOUND", "confidence": 0.0, "reason": "local-only mode",
                }
            )

        aliases_before = memory.aliases.get_alias_count()
        result = agent.run({"input_file": input_path, "session_id": session_id})
        aliases_after = memory.aliases.get_alias_count()

        if not result:
            C.fail(
                "SongMatchingAgent.run() 返回空结果。原项目的 BaseAgent.run 会吞掉内部异常，"
                "默认已短路 API 分支，所以现在只剩两种原因：① 曲库为空；② 输入 xlsx 第一列全为空。"
                "请先跑 scripts/doctor.py 自检。",
                code=7,
                session_id=session_id,
                hint="确认 songs 表有数据（scripts/stats.py），并确认订单 xlsx 第一列是曲名文本。",
            )

        payload = {
            "mode": "v2",
            "session_id": session_id,
            "input_file": input_path,
            "input_selection": how,
            "knowledge_base_songs": song_count,
            "recognition_layer": "project-api" if use_project_ai else "local-only",
            "total": result.get("total", 0),
            "auto_accepted": result.get("auto_accepted", 0),
            "sent_to_review": result.get("sent_to_review", 0),
            "unknown": result.get("unknown", 0),
            "outputs": _outputs_for(base, Config.PATHS["match_output"], "v2"),
            "aliases_learned_delta": aliases_after - aliases_before,
            "results_preview": result.get("results", [])[:20],
        }
        if result.get("unknown"):
            payload["agent_recognition_required"] = True
            payload["next_step_unknown"] = (
                f"有 {result['unknown']} 首需要 agent 判断：跑 "
                f"scripts/queue.py --session {session_id} 拿本地排序候选与历史参考，"
                "必要时联网查询，产出推荐选项交用户确认后用 scripts/onboard_apply.py 写回。"
            )
        else:
            payload["agent_recognition_required"] = False
        if result.get("sent_to_review"):
            payload["next_step"] = (
                f"有 {result['sent_to_review']} 首待审核：跑 scripts/queue.py --status both "
                f"--session {session_id} 取证据，人工确认后用 scripts/review_apply.py 写回。"
            )
    else:
        import src.matcher as matcher_module  # noqa: PLC0415

        use_project_ai = bool(args.use_project_ai)
        if use_project_ai:
            C.require_api_key("v1 的 API 兜底（--use-project-ai）")
        else:
            # v1 未命中时会调 ask_ai；默认短路成 NOT_FOUND。
            # 注意：matcher.py 用的是 `from src.ai_match import ask_ai`，
            # 所以必须替换 matcher 模块里的名字，替换 ai_match.ask_ai 无效。
            matcher_module.ask_ai = lambda query, candidates: {"match": "NOT_FOUND", "confidence": 0.0}
            C.warn("本地模式：v1 的 AI 兜底已短路，未命中项只会落到 doubt_{订单名}.xlsx。")

        matcher_module.run_match(input_path)
        payload = {
            "mode": "v1",
            "input_file": input_path,
            "input_selection": how,
            "knowledge_base_songs": song_count,
            "recognition_layer": "project-api" if use_project_ai else "local-only",
            "outputs": _outputs_for(base, Config.PATHS["match_output"], "v1"),
            "note": "v1 读的是 master.xlsx 而非 SQLite；未命中项（doubt_*.xlsx）建议改用 v2 + "
                    "scripts/queue.py 交给 agent 判断，v1 的 AI 路径模型名硬编码、且不返回推理理由。",
        }

    C.ok(**payload)


if __name__ == "__main__":
    main()
