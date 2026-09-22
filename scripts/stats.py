"""查看统计（等价 CLI 菜单 7），输出 JSON。

只读：不写数据库、不写任何文件（评测指标只计算，不落库）。

用法：
    py -3 scripts/stats.py                 # 全部统计
    py -3 scripts/stats.py --session <id>  # 附带某会话的 5 维评测指标
    py -3 scripts/stats.py --limit 10      # 最近会话条数
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="随舞曲库统计（只读）")
    parser.add_argument("--session", default=None, help="附带该会话的评测指标")
    parser.add_argument("--limit", type=int, default=5, help="最近匹配会话条数，默认 5")
    args = parser.parse_args()

    C.bootstrap()

    from config import Config  # noqa: PLC0415

    if not os.path.isfile(Config.PATHS["db"]):
        C.fail(
            "数据库尚未初始化（data/db/songs.db 不存在）。"
            "请先执行 scripts/migrate.py 完成 Excel → SQLite 迁移。",
            code=4,
            db_path=Config.PATHS["db"],
        )

    from src.memory.memory_manager import MemoryManager  # noqa: PLC0415

    memory = MemoryManager()
    db = memory.songs.db

    report: dict = {"db_path": Config.PATHS["db"]}

    report["memory"] = memory.get_memory_stats()
    report["reviews"] = memory.reviews.get_stats()

    report["recent_sessions"] = db.fetchall(
        "SELECT id, input_file, total_songs, auto_accepted, sent_to_review, unknown, "
        "started_at FROM match_sessions ORDER BY started_at DESC LIMIT ?",
        (args.limit,),
    )

    report["alias_growth_recent"] = db.fetchall(
        "SELECT date(created_at) AS dt, COUNT(*) AS cnt FROM aliases "
        "GROUP BY dt ORDER BY dt DESC LIMIT 10"
    )

    report["pending_review_sessions"] = db.fetchall(
        "SELECT id, input_file, sent_to_review FROM match_sessions "
        "WHERE sent_to_review > 0 ORDER BY started_at DESC LIMIT ?",
        (args.limit,),
    )
    report["unknown_sessions"] = db.fetchall(
        "SELECT id, input_file, unknown FROM match_sessions "
        "WHERE unknown > 0 ORDER BY started_at DESC LIMIT ?",
        (args.limit,),
    )

    try:
        report["audit_log_total"] = (db.fetchone("SELECT COUNT(*) AS n FROM audit_log") or {}).get("n")
    except Exception as exc:
        report["audit_log_total"] = f"unavailable: {exc}"

    # ---- 数据质量：别名覆盖率（真值口径）+ BV/时间段留空率 ----
    # 项目自带 get_memory_stats 的 alias_coverage = total_aliases/total_songs，
    # 是「平均每首几个别名」而非「有几成曲目有别名」（可 >100，有误导）。这里补真值口径。
    total_songs = (report.get("memory") or {}).get("total_songs", 0) or 0
    q = {
        "songs_with_alias": (db.fetchone(
            "SELECT COUNT(DISTINCT canonical_name) AS n FROM aliases") or {}).get("n", 0),
        "songs_without_bv": (db.fetchone(
            "SELECT COUNT(*) AS n FROM songs WHERE bv_id IS NULL OR bv_id = ''") or {}).get("n", 0),
        "songs_without_time_period": (db.fetchone(
            "SELECT COUNT(*) AS n FROM songs WHERE time_period IS NULL OR time_period = ''") or {}).get("n", 0),
    }
    q["alias_coverage_pct"] = round(q["songs_with_alias"] / total_songs * 100, 1) if total_songs else 0.0
    q["bv_fill_rate_pct"] = round((total_songs - q["songs_without_bv"]) / total_songs * 100, 1) if total_songs else 0.0
    q["time_fill_rate_pct"] = round((total_songs - q["songs_without_time_period"]) / total_songs * 100, 1) if total_songs else 0.0
    report["quality"] = q

    # ---- 人工 vs 自动：匹配会话聚合 + 别名来源分布 ----
    ms = db.fetchone(
        "SELECT COALESCE(SUM(auto_accepted),0) AS auto, "
        "COALESCE(SUM(sent_to_review),0) AS review, "
        "COALESCE(SUM(unknown),0) AS unknown FROM match_sessions"
    ) or {}
    auto_n = ms.get("auto", 0) or 0
    manual_n = (ms.get("review", 0) or 0) + (ms.get("unknown", 0) or 0)
    denom = auto_n + manual_n
    alias_sources = db.fetchall("SELECT source, COUNT(*) AS cnt FROM aliases GROUP BY source")
    rev = report.get("reviews") or {}
    report["manual_vs_auto"] = {
        "auto_accepted": auto_n,
        "sent_to_review": ms.get("review", 0) or 0,
        "unknown": ms.get("unknown", 0) or 0,
        "auto_hit_rate_pct": round(auto_n / denom * 100, 1) if denom else 0.0,
        "aliases_by_source": {r.get("source") or "(空)": r.get("cnt") for r in alias_sources},
        "reviews_manual_decisions": (rev.get("approved", 0) or 0)
        + (rev.get("edited", 0) or 0) + (rev.get("rejected", 0) or 0),
    }

    if args.session:
        try:
            from src.eval.metrics import compute_all  # noqa: PLC0415

            report["eval_metrics"] = compute_all(args.session)
        except Exception as exc:
            report["eval_metrics_error"] = f"{type(exc).__name__}: {exc}"

    C.ok(**report)


if __name__ == "__main__":
    main()
