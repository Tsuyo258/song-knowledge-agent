"""历史自动命中率曲线（只读），验证「别名飞轮」是否在起效。

原理：每次 scripts/match.py 都会在 match_sessions 留一行，记录 total / auto_accepted /
sent_to_review / unknown。随着别名积累，同类输入的自动命中率应上升。
本脚本把这些行按时间排成一条曲线，并给出趋势判断（improving / flat / declining / no_data）。

用法：
    py -3 scripts/backtest.py               # 全部会话的自动命中率曲线
    py -3 scripts/backtest.py --limit 20    # 只看最近 20 个会话
    py -3 scripts/backtest.py --min-songs 10  # 只统计曲目数 >= 10 的会话
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402


def _trend(first: float, last: float) -> str:
    """按首尾自动命中率的差值判趋势（阈值 5pp，避免噪声抖动误报）。"""
    if first <= 0 and last <= 0:
        return "no_data"
    if last - first >= 0.05:
        return "improving"
    if last - first <= -0.05:
        return "declining"
    return "flat"


def main() -> None:
    parser = argparse.ArgumentParser(description="历史自动命中率曲线（只读）")
    parser.add_argument("--limit", type=int, default=0, help="只看最近 N 个会话（0=全部），默认全部")
    parser.add_argument("--min-songs", type=int, default=0, help="只统计 total_songs >= N 的会话，默认 0")
    args = parser.parse_args()

    C.bootstrap()

    from config import Config  # noqa: PLC0415

    if not os.path.isfile(Config.PATHS["db"]):
        C.fail(
            "数据库尚未初始化（data/db/songs.db 不存在）。"
            "请先 scripts/migrate.py 建库并至少跑过一次 scripts/match.py。",
            code=4, db_path=Config.PATHS["db"],
        )

    from src.memory.memory_manager import MemoryManager  # noqa: PLC0415

    memory = MemoryManager()
    db = memory.songs.db

    sessions = db.fetchall(
        "SELECT id, input_file, total_songs, auto_accepted, sent_to_review, unknown, started_at "
        "FROM match_sessions ORDER BY started_at ASC"
    )
    sessions = [s for s in sessions if (s.get("total_songs") or 0) >= args.min_songs]
    if args.limit:
        sessions = sessions[-args.limit:]

    points = []
    for s in sessions:
        total = s.get("total_songs") or 0
        auto = s.get("auto_accepted") or 0
        manual = (s.get("sent_to_review") or 0) + (s.get("unknown") or 0)
        points.append({
            "session_id": s.get("id"),
            "input_file": s.get("input_file"),
            "started_at": s.get("started_at"),
            "total": total,
            "auto": auto,
            "manual": manual,
            "auto_hit_rate": round(auto / total, 4) if total else 0.0,
        })

    # 别名累计增长（飞轮的实际载体）：按天聚合并累计
    alias_growth = db.fetchall(
        "SELECT date(created_at) AS dt, COUNT(*) AS cnt FROM aliases GROUP BY dt ORDER BY dt ASC"
    )
    alias_cumulative = []
    acc = 0
    for r in alias_growth:
        acc += r.get("cnt", 0) or 0
        alias_cumulative.append({"date": r.get("dt"), "new": r.get("cnt", 0), "cumulative": acc})

    first = points[0]["auto_hit_rate"] if points else 0.0
    last = points[-1]["auto_hit_rate"] if points else 0.0

    C.ok(
        db_path=Config.PATHS["db"],
        sessions=len(points),
        curve=points,
        alias_growth=alias_cumulative,
        summary={
            "first_auto_hit_rate": first,
            "last_auto_hit_rate": last,
            "delta": round(last - first, 4),
            "trend": _trend(first, last),
            "total_auto": sum(p["auto"] for p in points),
            "total_manual": sum(p["manual"] for p in points),
        },
        hint=(
            "trend=improving 说明别名飞轮在起效；flat/declining 说明归档没跟上——"
            "看 alias_growth 是否停滞，以及 scripts/stats.py 的 quality.alias_coverage_pct 是否偏低。"
        ),
    )


if __name__ == "__main__":
    main()
