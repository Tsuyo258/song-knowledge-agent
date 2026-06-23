"""
Excel -> SQLite Data Migration

Migrates existing master.xlsx and match_output data into SQLite.
Migration is idempotent: existing records are not duplicated.
"""
import os
import pandas as pd
from src.storage.database import Database
from src.storage.schema import ensure_tables


def migrate_excel_to_sqlite(master_path: str, match_output_dir: str = None) -> dict:
    """Migrate Excel data to SQLite.

    Args:
        master_path:      Path to master.xlsx
        match_output_dir: Path to match_output directory (optional)

    Returns:
        dict: {"songs": N, "aliases": M, "reviews": K, "errors": [...]}
    """
    stats = {"songs": 0, "aliases": 0, "reviews": 0, "errors": []}

    db = Database.get()
    ensure_tables(db.conn)

    # ============================================================
    # 1. Migrate songs (master.xlsx -> songs table)
    # ============================================================
    if not os.path.exists(master_path):
        stats["errors"].append(f"master.xlsx not found: {master_path}")
        return stats

    try:
        df_master = pd.read_excel(master_path)
        print(f"  [migration] read master.xlsx: {len(df_master)} records")

        for _, row in df_master.iterrows():
            name = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
            bv = str(row.iloc[1]) if len(row) > 1 and pd.notna(row.iloc[1]) else ""
            time = str(row.iloc[2]) if len(row) > 2 and pd.notna(row.iloc[2]) else ""

            if not name:
                continue

            # Skip if already exists
            existing = db.fetchone(
                "SELECT id FROM songs WHERE name = ? AND bv_id = ?",
                (name, bv),
            )
            if existing:
                continue

            db.insert(
                "INSERT INTO songs (name, bv_id, time_period, source_file, added_by) VALUES (?, ?, ?, ?, ?)",
                (name, bv, time, "migration", "migration"),
            )
            stats["songs"] += 1

        print(f"  [migration] songs inserted: {stats['songs']}")

    except Exception as e:
        stats["errors"].append(f"Failed to migrate master.xlsx: {e}")

    # ============================================================
    # 2. Migrate historical match results as review records
    # ============================================================
    if match_output_dir and os.path.isdir(match_output_dir):
        doubt_path = os.path.join(match_output_dir, "doubt_all.xlsx")
        if os.path.exists(doubt_path):
            try:
                df_doubt = pd.read_excel(doubt_path)
                print(f"  [migration] read doubt_all.xlsx: {len(df_doubt)} pending reviews")

                for _, row in df_doubt.iterrows():
                    original = str(row.get("原始输入", ""))
                    suggested = str(row.get("AI建议", "")) if "AI建议" in row else ""
                    confidence = float(row.get("置信度", 0)) if "置信度" in row else 0.0

                    if not original:
                        continue

                    db.insert(
                        """INSERT INTO reviews
                           (original_query, suggested_match, ai_confidence, human_decision, session_id)
                           VALUES (?, ?, ?, 'pending', 'migration')""",
                        (original, suggested, confidence),
                    )
                    stats["reviews"] += 1

                print(f"  [migration] reviews inserted: {stats['reviews']}")

            except Exception as e:
                stats["errors"].append(f"Failed to migrate doubt_all.xlsx: {e}")

    # ============================================================
    # 3. Summary
    # ============================================================
    print(f"\n[migration] Complete: {stats['songs']} songs, {stats['reviews']} reviews")
    if stats["errors"]:
        print(f"[migration] Errors: {stats['errors']}")

    return stats


def is_migration_needed() -> bool:
    """Check if migration is needed (songs table empty)."""
    try:
        db = Database.get()
        row = db.fetchone("SELECT COUNT(*) as cnt FROM songs")
        return row["cnt"] == 0
    except Exception:
        return True
