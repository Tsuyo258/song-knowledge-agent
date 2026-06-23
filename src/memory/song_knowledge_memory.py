"""
Song Knowledge Memory — 曲目知识记忆

存储标准曲目元数据，支持精确匹配、模糊匹配、候选列表检索。
对应 PRD 的 Song Knowledge Memory 和曲目知识库（songs 表）。
"""
from src.memory.base_memory import BaseMemory


class SongKnowledgeMemory(BaseMemory):
    """曲目知识记忆"""

    def search(self, query: str, **kwargs) -> list[dict]:
        """通用搜索：按曲名精确查找。

        Args:
            query: 标准曲名

        Returns:
            匹配的曲目记录列表
        """
        return self.db.fetchall(
            "SELECT * FROM songs WHERE name = ?",
            (query,),
        )

    def insert(self, data: dict) -> int | None:
        """插入新曲目。

        Args:
            data: {"name": str, "bv_id": str, "time_period": str, ...}

        Returns:
            新记录 ID
        """
        return self.db.insert(
            """INSERT INTO songs (name, bv_id, time_period, source_file, added_by, confirmed_by)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                data.get("name", ""),
                data.get("bv_id", ""),
                data.get("time_period", ""),
                data.get("source_file", ""),
                data.get("added_by", "agent_v2"),
                data.get("confirmed_by", ""),
            ),
        )

    def update(self, record_id: int, data: dict) -> bool:
        """更新曲目元数据。

        Args:
            record_id: songs.id
            data:       要更新的字段

        Returns:
            是否成功
        """
        if "updated_at" not in data:
            data["updated_at"] = "datetime('now','localtime')"

        sets = ", ".join(f"{k} = ?" for k in data.keys())
        rowcount = self.db.update(
            f"UPDATE songs SET {sets} WHERE id = ?",
            (*data.values(), record_id),
        )
        return rowcount > 0

    # ============================================================
    # 精确匹配
    # ============================================================

    def search_exact(self, name: str) -> dict | None:
        """精确匹配曲名（大小写敏感）。

        Args:
            name: 清洗后的曲名

        Returns:
            匹配的曲目 dict，或 None
        """
        return self.db.fetchone(
            "SELECT * FROM songs WHERE name = ?",
            (name,),
        )

    def search_exact_insensitive(self, name: str) -> dict | None:
        """大小写不敏感的精确匹配。

        Args:
            name: 清洗后的曲名

        Returns:
            匹配的曲目 dict，或 None
        """
        return self.db.fetchone(
            "SELECT * FROM songs WHERE LOWER(name) = LOWER(?)",
            (name,),
        )

    def exists(self, name: str, bv_id: str = "") -> bool:
        """检查曲目是否已存在。

        Args:
            name:  曲名
            bv_id: BV号（可选）

        Returns:
            是否存在
        """
        if bv_id:
            row = self.db.fetchone(
                "SELECT id FROM songs WHERE name = ? AND bv_id = ?",
                (name, bv_id),
            )
        else:
            row = self.db.fetchone(
                "SELECT id FROM songs WHERE name = ?",
                (name,),
            )
        return row is not None

    # ============================================================
    # 模糊匹配
    # ============================================================

    def search_fuzzy(self, name: str, limit: int = 50) -> list[dict]:
        """模糊匹配：按子串检索候选曲目。

        策略：
        1. 先尝试 LIKE '%name%' 精确子串匹配
        2. 若结果不足，按首字符匹配放宽条件
        3. 最终返回去重后的候选列表

        Args:
            name:  清洗后的曲名
            limit: 最大候选数

        Returns:
            候选曲目列表（按匹配度排序）
        """
        results = []

        # Level 1: 完整子串匹配
        rows = self.db.fetchall(
            "SELECT * FROM songs WHERE name LIKE ? LIMIT ?",
            (f"%{name}%", limit),
        )
        results.extend(rows)

        # Level 2: 若结果不足，按前2字符匹配
        if len(results) < limit and len(name) >= 2:
            prefix = name[:2]
            existing_ids = {r["id"] for r in results}
            rows = self.db.fetchall(
                "SELECT * FROM songs WHERE name LIKE ? LIMIT ?",
                (f"%{prefix}%", limit),
            )
            for r in rows:
                if r["id"] not in existing_ids:
                    results.append(r)

        # Level 3: 若结果仍不足，按单个有意义字符匹配
        if len(results) < 5 and len(name) >= 1:
            existing_ids = {r["id"] for r in results}
            # 取第一个非ASCII字符
            char = name[0]
            rows = self.db.fetchall(
                "SELECT * FROM songs WHERE name LIKE ? LIMIT ?",
                (f"%{char}%", limit),
            )
            for r in rows:
                if r["id"] not in existing_ids:
                    results.append(r)

        return results[:limit]

    def get_candidates(self, name: str, limit: int = 50) -> list[str]:
        """获取候选曲名列表（仅名称字符串）。

        Args:
            name:  清洗后的曲名
            limit: 最大候选数

        Returns:
            候选曲名列表
        """
        results = self.search_fuzzy(name, limit)
        return list(dict.fromkeys(r["name"] for r in results))  # 去重保序

    def get_all_names(self) -> list[str]:
        """获取全部曲名列表（用于构建 O(1) 精确匹配索引）。"""
        rows = self.db.fetchall("SELECT name FROM songs")
        return [r["name"] for r in rows]

    def get_all(self) -> list[dict]:
        """获取全部曲目记录。"""
        return self.db.fetchall("SELECT * FROM songs ORDER BY name")
