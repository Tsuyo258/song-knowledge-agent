import os
import glob
import pandas as pd
from src.cleaner import clean_song_name
from config import Config


def load_raw_files():
    files = glob.glob(os.path.join(Config.PATHS["raw"], "*.xlsx"))
    all_data = []

    for f in files:
        df = pd.read_excel(f)

        for _, row in df.iterrows():
            name = row.iloc[0]
            bv = row.iloc[1] if len(row) > 1 else ""
            time = row.iloc[2] if len(row) > 2 else ""

            cleaned = clean_song_name(name)
            if not cleaned:
                continue

            all_data.append({
                "曲名": cleaned,
                "BV号": str(bv),
                "时间段": str(time)
            })

    return pd.DataFrame(all_data)


def sync_to_sqlite(df_merged, added):
    """双写：将新增曲目同步写入 SQLite songs 表。

    Args:
        df_merged: 合并后的完整 DataFrame
        added:     set of (曲名, BV号) 新增的曲目
    """
    if not added:
        return 0

    try:
        from src.storage.database import Database
        db = Database.get()
        count = 0

        for name, bv in added:
            # 检查是否已存在
            existing = db.fetchone(
                "SELECT id FROM songs WHERE name = ? AND bv_id = ?",
                (name, str(bv)),
            )
            if not existing:
                db.insert(
                    "INSERT INTO songs (name, bv_id, time_period, source_file, added_by) VALUES (?, ?, ?, ?, ?)",
                    (name, str(bv), "", "build", "build"),
                )
                count += 1

        if count > 0:
            print(f"  [SQLite] synced: +{count} songs")

        return count

    except Exception as e:
        print(f"  [SQLite] sync skipped: {e}")
        return 0