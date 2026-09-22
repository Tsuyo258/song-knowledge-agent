"""数据迁移：Excel → SQLite（等价 CLI 菜单 6），非交互。

首次使用时必须先跑这一步，否则本地匹配没有任何曲库可查。

已迁移过时会拒绝重复迁移，除非显式 --force。

用法：
    py -3 scripts/migrate.py            # 未迁移则迁移；已迁移则报告并退出
    py -3 scripts/migrate.py --force    # 强制重新迁移（跳过重复记录）
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Excel → SQLite 迁移")
    parser.add_argument("--force", action="store_true", help="已迁移过也重新迁移")
    args = parser.parse_args()

    C.bootstrap()

    from config import Config  # noqa: PLC0415
    from src.storage.migration import is_migration_needed, migrate_excel_to_sqlite  # noqa: PLC0415

    master = Config.PATHS["master"]
    if not os.path.isfile(master):
        C.fail(
            f"找不到 master.xlsx：{master}。"
            "请先放入 data/db/master.xlsx，或先跑 scripts/build_db.py 从 data/raw/ 构建。",
            code=5,
            master_path=master,
        )

    needed = is_migration_needed()
    if not needed and not args.force:
        C.ok(
            migrated=False,
            already_migrated=True,
            note="数据库已有数据，未重复迁移。确实需要重迁请加 --force。",
            db_path=Config.PATHS["db"],
        )
        return

    stats = migrate_excel_to_sqlite(master, Config.PATHS["match_output"])

    from src.storage.database import Database  # noqa: PLC0415

    db = Database.get(Config.PATHS["db"])
    counts = {}
    for table in ("songs", "aliases", "reviews", "match_sessions"):
        try:
            counts[table] = (db.fetchone(f"SELECT COUNT(*) AS n FROM {table}") or {}).get("n")
        except Exception as exc:
            counts[table] = f"unavailable: {exc}"

    C.ok(
        migrated=True,
        forced=bool(args.force),
        migration_stats=stats,
        db_path=Config.PATHS["db"],
        counts=counts,
    )


if __name__ == "__main__":
    main()
