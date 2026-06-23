"""
数据库 Schema 定义

所有 DDL 集中管理，通过 ensure_tables() 一次性建表。
所有表使用 IF NOT EXISTS，幂等安全。
"""
import sqlite3


DDL = {
    "songs": """
        CREATE TABLE IF NOT EXISTS songs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            name            TEXT    NOT NULL,
            bv_id           TEXT    DEFAULT '',
            time_period     TEXT    DEFAULT '',
            bpm_range       TEXT    DEFAULT '',
            style_tags      TEXT    DEFAULT '',
            source_work     TEXT    DEFAULT '',
            key_timestamps  TEXT    DEFAULT '',
            source_file     TEXT    DEFAULT '',
            added_by        TEXT    DEFAULT 'agent_v2',
            confirmed_by    TEXT    DEFAULT '',
            created_at      TEXT    DEFAULT (datetime('now','localtime')),
            updated_at      TEXT    DEFAULT (datetime('now','localtime')),
            UNIQUE(name, bv_id)
        )
    """,

    "aliases": """
        CREATE TABLE IF NOT EXISTS aliases (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            alias           TEXT    NOT NULL UNIQUE,
            canonical_name  TEXT    NOT NULL,
            source          TEXT    DEFAULT 'auto',
            confidence      REAL    DEFAULT 1.0,
            created_at      TEXT    DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (canonical_name) REFERENCES songs(name)
        )
    """,

    "reviews": """
        CREATE TABLE IF NOT EXISTS reviews (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            original_query    TEXT    NOT NULL,
            suggested_match   TEXT    DEFAULT '',
            ai_confidence     REAL    DEFAULT 0.0,
            ai_reason         TEXT    DEFAULT '',
            human_decision    TEXT    NOT NULL,
            human_correction  TEXT    DEFAULT '',
            reviewer          TEXT    DEFAULT '',
            session_id        TEXT    DEFAULT '',
            reviewed_at       TEXT    DEFAULT (datetime('now','localtime'))
        )
    """,

    "audit_log": """
        CREATE TABLE IF NOT EXISTS audit_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp   TEXT    DEFAULT (datetime('now','localtime')),
            agent_type  TEXT    NOT NULL,
            tool_name   TEXT    DEFAULT '',
            action      TEXT    NOT NULL,
            input_data  TEXT    DEFAULT '',
            output_data TEXT    DEFAULT '',
            status      TEXT    DEFAULT 'success',
            duration_ms INTEGER DEFAULT 0
        )
    """,

    "match_sessions": """
        CREATE TABLE IF NOT EXISTS match_sessions (
            id              TEXT    PRIMARY KEY,
            input_file      TEXT    NOT NULL,
            total_songs     INTEGER NOT NULL,
            auto_accepted   INTEGER DEFAULT 0,
            sent_to_review  INTEGER DEFAULT 0,
            unknown         INTEGER DEFAULT 0,
            started_at      TEXT    DEFAULT (datetime('now','localtime')),
            completed_at    TEXT
        )
    """,

    "eval_metrics": """
        CREATE TABLE IF NOT EXISTS eval_metrics (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  TEXT    NOT NULL,
            dimension   TEXT    NOT NULL,
            metric_name TEXT    NOT NULL,
            value       REAL    NOT NULL,
            recorded_at TEXT    DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (session_id) REFERENCES match_sessions(id)
        )
    """,
}

INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_songs_name ON songs(name)",
    "CREATE INDEX IF NOT EXISTS idx_aliases_alias ON aliases(alias)",
    "CREATE INDEX IF NOT EXISTS idx_aliases_canonical ON aliases(canonical_name)",
    "CREATE INDEX IF NOT EXISTS idx_reviews_original ON reviews(original_query)",
    "CREATE INDEX IF NOT EXISTS idx_reviews_session ON reviews(session_id)",
    "CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_log(timestamp)",
    "CREATE INDEX IF NOT EXISTS idx_eval_session ON eval_metrics(session_id)",
]


def ensure_tables(conn: sqlite3.Connection):
    """幂等建表 + 创建索引。

    Args:
        conn: sqlite3.Connection 实例
    """
    for table_name, ddl in DDL.items():
        conn.execute(ddl)

    for idx_sql in INDEXES:
        conn.execute(idx_sql)

    conn.commit()
