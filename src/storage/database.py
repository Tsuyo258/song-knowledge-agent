"""
SQLite 数据库连接单例

使用 WAL 模式以支持更好的并发读取，启用外键约束。
整个应用通过 Database.get() 获取唯一连接。
"""
import sqlite3
import os
from threading import Lock


class Database:
    """SQLite 连接单例"""

    _instance = None
    _lock = Lock()

    def __init__(self, db_path: str):
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")

    @classmethod
    def get(cls, db_path: str = None) -> "Database":
        """获取数据库单例。

        Args:
            db_path: 数据库文件路径。首次调用时必须传入或已设置 Config。
                     后续调用可省略。

        Returns:
            Database 实例
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    if db_path is None:
                        from config import Config
                        db_path = Config.PATHS["db"]
                    cls._instance = cls(db_path)
                    # 建表
                    from src.storage.schema import ensure_tables
                    ensure_tables(cls._instance.conn)
        return cls._instance

    def execute(self, sql: str, params=()) -> sqlite3.Cursor:
        """执行 SQL，返回 cursor。"""
        return self.conn.execute(sql, params)

    def executemany(self, sql: str, params=()) -> sqlite3.Cursor:
        """批量执行 SQL。"""
        return self.conn.executemany(sql, params)

    def fetchone(self, sql: str, params=()) -> dict | None:
        """查询单行，返回 dict 或 None。"""
        cursor = self.conn.execute(sql, params)
        row = cursor.fetchone()
        return dict(row) if row else None

    def fetchall(self, sql: str, params=()) -> list[dict]:
        """查询多行，返回 list[dict]。"""
        cursor = self.conn.execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]

    def insert(self, sql: str, params=()) -> int:
        """执行 INSERT，返回 lastrowid。"""
        cursor = self.conn.execute(sql, params)
        self.conn.commit()
        return cursor.lastrowid

    def update(self, sql: str, params=()) -> int:
        """执行 UPDATE/DELETE，返回影响行数。"""
        cursor = self.conn.execute(sql, params)
        self.conn.commit()
        return cursor.rowcount

    def close(self):
        """关闭数据库连接（通常仅在应用退出时调用）。"""
        if self.conn:
            self.conn.close()
            self.__class__._instance = None
