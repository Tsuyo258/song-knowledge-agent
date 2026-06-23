"""
Alias Memory — 别名记忆

存储曲目别名映射（民间称呼、罗马音、多语言变体等 → 标准曲名）。
提供 O(1) 精确查找，是 Agent Flywheel 的核心驱动记忆。
对应 PRD 的 Alias Memory。
"""
from src.memory.base_memory import BaseMemory


class AliasMemory(BaseMemory):
    """别名记忆"""

    def search(self, query: str, **kwargs) -> list[dict]:
        """按别名搜索。

        Args:
            query: 别名字符串（已清洗）

        Returns:
            匹配的别名记录列表
        """
        return self.db.fetchall(
            "SELECT * FROM aliases WHERE alias = ?",
            (query,),
        )

    def insert(self, data: dict) -> int | None:
        """插入新别名映射。

        Args:
            data: {
                "alias": str,           # 别名字符串
                "canonical_name": str,  # 标准曲名
                "source": str,          # 'auto' | 'human' | 'ai'
                "confidence": float,    # 置信度 0.0~1.0
            }

        Returns:
            新记录 ID，或 None（UNIQUE 冲突时）
        """
        try:
            return self.db.insert(
                """INSERT INTO aliases (alias, canonical_name, source, confidence)
                   VALUES (?, ?, ?, ?)""",
                (
                    data.get("alias", ""),
                    data.get("canonical_name", ""),
                    data.get("source", "auto"),
                    data.get("confidence", 1.0),
                ),
            )
        except Exception:
            # UNIQUE 冲突或其他插入错误，静默忽略
            return None

    def update(self, record_id: int, data: dict) -> bool:
        """更新别名记录。

        Args:
            record_id: aliases.id
            data:       要更新的字段

        Returns:
            是否成功
        """
        sets = ", ".join(f"{k} = ?" for k in data.keys())
        rowcount = self.db.update(
            f"UPDATE aliases SET {sets} WHERE id = ?",
            (*data.values(), record_id),
        )
        return rowcount > 0

    # ============================================================
    # 便捷方法
    # ============================================================

    def get_canonical(self, alias: str) -> str | None:
        """查询别名对应的标准曲名。

        Args:
            alias: 别名字符串（已清洗）

        Returns:
            标准曲名，或 None（无映射）
        """
        row = self.db.fetchone(
            "SELECT canonical_name, confidence FROM aliases WHERE LOWER(alias) = LOWER(?)",
            (alias,),
        )
        if row:
            return row["canonical_name"]
        return None

    def learn_alias(
        self,
        alias: str,
        canonical_name: str,
        source: str = "auto",
        confidence: float = 0.8,
    ) -> bool:
        """学习新别名（AI 匹配或人工确认后调用）。

        Args:
            alias:          新发现别名字符串
            canonical_name: 对应的标准曲名
            source:         来源（'auto' | 'human' | 'ai'）
            confidence:     置信度

        Returns:
            是否成功插入
        """
        if not alias or not canonical_name:
            return False

        # 不学自己到自己的映射
        if alias.lower() == canonical_name.lower():
            return False

        result = self.insert({
            "alias": alias,
            "canonical_name": canonical_name,
            "source": source,
            "confidence": confidence,
        })
        return result is not None

    def get_alias_count(self) -> int:
        """获取别名总数。"""
        row = self.db.fetchone("SELECT COUNT(*) as cnt FROM aliases")
        return row["cnt"] if row else 0

    def get_all_aliases(self) -> list[dict]:
        """获取全部别名记录。"""
        return self.db.fetchall("SELECT * FROM aliases ORDER BY created_at DESC")
