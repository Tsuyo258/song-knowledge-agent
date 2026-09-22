"""环境自检：在任何流程前先跑这个，确认「能跑什么、不能跑什么」。

只读，不写任何文件。

用法：
    py -3 scripts/doctor.py
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="环境自检：确认能跑什么、不能跑什么（只读）")
    parser.parse_args()

    root = C.bootstrap()

    report: dict = {
        "project_home": root,
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "deps": {
            name: _module_available(name)
            for name in ("pandas", "openpyxl", "openai", "dotenv", "yt_dlp")
        },
        "ffmpeg": shutil.which("ffmpeg") is not None,
    }

    # ---- 配置与密钥 ----
    from config import Config  # noqa: PLC0415

    env_path = os.path.join(root, ".env")
    report["env_file"] = {"path": env_path, "exists": os.path.isfile(env_path)}
    report["api_key_present"] = bool(Config.DEEPSEEK_API_KEY)
    report["model"] = {
        "base_url": Config.DEEPSEEK_BASE_URL,
        "model": Config.DEEPSEEK_MODEL,
        "temperature": Config.AI_TEMPERATURE,
        "max_tokens": Config.AI_MAX_TOKENS,
    }
    report["thresholds"] = {
        "auto_accept_gte": Config.CONFIDENCE_AUTO,
        "review_gte": Config.CONFIDENCE_REVIEW,
        "ai_max_candidates": Config.AI_MAX_CANDIDATES,
    }

    # ---- 数据面 ----
    def _ls(path: str, pattern: str = "") -> list[str]:
        if not os.path.isdir(path):
            return []
        names = sorted(os.listdir(path))
        if pattern:
            names = [n for n in names if n.lower().endswith(pattern)]
        return [os.path.join(path, n) for n in names]

    report["paths"] = dict(Config.PATHS)
    report["raw_files"] = _ls(Config.PATHS["raw"], ".xlsx")
    report["match_output_files"] = [
        p for p in _ls(Config.PATHS["match_output"]) if os.path.isfile(p)
    ]
    report["master_xlsx_exists"] = os.path.isfile(Config.PATHS["master"])
    report["db_exists"] = os.path.isfile(Config.PATHS["db"])

    # ---- 数据库内容（只读；库不存在则明确说明未初始化）----
    db_counts: dict = {}
    if report["db_exists"]:
        try:
            from src.storage.database import Database  # noqa: PLC0415

            db = Database.get(Config.PATHS["db"])
            for table in ("songs", "aliases", "reviews", "audit_log", "match_sessions", "eval_metrics"):
                try:
                    row = db.fetchone(f"SELECT COUNT(*) AS n FROM {table}")
                    db_counts[table] = row["n"] if row else None
                except Exception as exc:  # 表缺失
                    db_counts[table] = f"unavailable: {exc}"
        except Exception as exc:
            db_counts["error"] = str(exc)
    else:
        db_counts["error"] = "数据库尚未初始化，请先执行 scripts/migrate.py 或 scripts/build_db.py"
    report["db_counts"] = db_counts

    # ---- 能力判定：明确告诉 agent 现在能做什么 ----
    degradations: list[str] = []
    if not report["master_xlsx_exists"] and not db_counts.get("songs"):
        degradations.append(
            "曲库为空：识别依赖本地曲库排序候选，请先把 master.xlsx 放到 data/db/ 后跑 "
            "scripts/migrate.py（Excel → SQLite）。"
        )
    if not report["deps"]["pandas"] or not report["deps"]["openpyxl"]:
        degradations.append("缺少 pandas/openpyxl：Excel 读写不可用，请 py -3 -m pip install -r requirements.txt。")
    if not report["ffmpeg"]:
        degradations.append("未检测到 ffmpeg：菜单 8/9 的剪辑能力不可用（与识别链路无关）。")
    if not report["api_key_present"]:
        degradations.append(
            "无 DEEPSEEK_API_KEY：这不影响识别——识别已由 agent 承担（scripts/queue.py + 联网查询）；"
            "仅项目自带的 API 兜底（match.py --use-project-ai）不可用。"
        )

    report["degradations"] = degradations
    report["capabilities"] = {
        "local_deterministic_match": True,
        "agent_recognition": True,
        "local_candidate_ranking": True,
        "project_api_fallback": report["api_key_present"],
        "clipping": report["ffmpeg"],
    }
    report["recognition_architecture"] = (
        "第1层 本地确定性（match.py：别名/精确/大小写不敏感）；"
        "第2层 agent 判断（queue.py 给本地排序候选+历史参考 → 必要时联网 → 推荐选项交用户确认 → 写回）；"
        "第3层 可选的项目 API 兜底（match.py --use-project-ai，需 Key，默认关闭）。"
    )
    C.ok(**report)


if __name__ == "__main__":
    main()
