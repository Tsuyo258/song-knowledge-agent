"""构建曲库（等价 CLI 菜单 1），非交互。

从 data/raw/ 读取原始文件 → 备份 master.xlsx → 合并去重 → 写回 master.xlsx
→ 写新增日志 → 双写 SQLite。

会写文件（master.xlsx、history 备份、logs、SQLite）。默认需要 --yes 确认，
或用 --dry-run 只预览将要新增的条数。

用法：
    py -3 scripts/build_db.py --dry-run
    py -3 scripts/build_db.py --yes
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__

import _common as C  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="构建/更新曲库（Excel + SQLite）")
    parser.add_argument("--dry-run", action="store_true", help="只预览，不写任何文件")
    parser.add_argument("--yes", action="store_true", help="确认执行写入")
    args = parser.parse_args()

    C.bootstrap()

    import pandas as pd  # noqa: PLC0415

    from config import Config  # noqa: PLC0415
    from src.builder import load_raw_files, sync_to_sqlite  # noqa: PLC0415
    from src.logger import log_added  # noqa: PLC0415
    from src.merger import merge  # noqa: PLC0415
    from src.versioning import backup  # noqa: PLC0415

    for key in ("raw", "history", "logs", "match_output"):
        os.makedirs(Config.PATHS[key], exist_ok=True)

    df_new = load_raw_files()
    if df_new is None or getattr(df_new, "empty", True):
        C.fail(
            f"data/raw/ 中没有可加载的原始数据（目录：{Config.PATHS['raw']}）。"
            "请先把订单 xlsx 放入该目录。",
            code=5,
            raw_dir=Config.PATHS["raw"],
        )

    if os.path.isfile(Config.PATHS["master"]):
        df_master = pd.read_excel(Config.PATHS["master"])
    else:
        df_master = pd.DataFrame(columns=["曲名", "BV号", "时间段"])

    df_all, added = merge(df_master, df_new)

    if args.dry_run or not args.yes:
        C.ok(
            dry_run=True,
            raw_rows=len(df_new),
            master_rows=len(df_master),
            merged_rows=len(df_all),
            would_add=len(added),
            added_preview=list(added)[:20],
            note="未写入任何文件。确认无误后加 --yes 执行。",
            master_path=Config.PATHS["master"],
        )
        return

    backup(Config.PATHS["master"], Config.PATHS["history"])
    df_all.to_excel(Config.PATHS["master"], index=False)
    log_added(added, Config.PATHS["logs"])
    sync_to_sqlite(df_all, added)

    C.ok(
        dry_run=False,
        raw_rows=len(df_new),
        master_rows=len(df_master),
        merged_rows=len(df_all),
        added=len(added),
        master_path=Config.PATHS["master"],
        db_path=Config.PATHS["db"],
        note="注意：sync_to_sqlite 会把 time_period 写成空串（原项目既有行为）；要保留时间段请用 scripts/migrate.py。",
    )


if __name__ == "__main__":
    main()
