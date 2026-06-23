"""
Review Memory — 审核记忆

存储所有人工审核结果，支持历史查询、复盘分析和 Agent 推理质量评估。
对应 PRD 的 Review Memory。
"""
from src.memory.base_memory import BaseMemory


class ReviewMemory(BaseMemory):
    """审核记忆"""

    def search(self, query: str, **kwargs) -> list[dict]:
        """搜索历史审核记录。

        Args:
            query: 原始输入曲名（部分匹配）
            **kwargs:
                limit: int — 最大返回数（默认 10）
                decision: str — 过滤审核类型

        Returns:
            匹配的审核记录列表
        """
        limit = kwargs.get("limit", 10)
        decision = kwargs.get("decision")

        if decision:
            return self.db.fetchall(
                """SELECT * FROM reviews
                   WHERE original_query LIKE ? AND human_decision = ?
                   ORDER BY reviewed_at DESC LIMIT ?""",
                (f"%{query}%", decision, limit),
            )
        else:
            return self.db.fetchall(
                """SELECT * FROM reviews
                   WHERE original_query LIKE ?
                   ORDER BY reviewed_at DESC LIMIT ?""",
                (f"%{query}%", limit),
            )

    def insert(self, data: dict) -> int | None:
        """插入审核记录。

        Args:
            data: {
                "original_query": str,
                "suggested_match": str,
                "ai_confidence": float,
                "ai_reason": str,
                "human_decision": str,       # 'approved' | 'edited' | 'rejected'
                "human_correction": str,
                "reviewer": str,
                "session_id": str,
            }

        Returns:
            新记录 ID
        """
        return self.db.insert(
            """INSERT INTO reviews
               (original_query, suggested_match, ai_confidence, ai_reason,
                human_decision, human_correction, reviewer, session_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data.get("original_query", ""),
                data.get("suggested_match", ""),
                data.get("ai_confidence", 0.0),
                data.get("ai_reason", ""),
                data.get("human_decision", "pending"),
                data.get("human_correction", ""),
                data.get("reviewer", ""),
                data.get("session_id", ""),
            ),
        )

    def update(self, record_id: int, data: dict) -> bool:
        """更新审核记录。

        Args:
            record_id: reviews.id
            data:       要更新的字段

        Returns:
            是否成功
        """
        sets = ", ".join(f"{k} = ?" for k in data.keys())
        rowcount = self.db.update(
            f"UPDATE reviews SET {sets} WHERE id = ?",
            (*data.values(), record_id),
        )
        return rowcount > 0

    # ============================================================
    # 便捷方法
    # ============================================================

    def record_decision(
        self,
        original_query: str,
        suggested_match: str,
        ai_confidence: float,
        human_decision: str,
        human_correction: str = "",
        ai_reason: str = "",
        reviewer: str = "",
        session_id: str = "",
    ) -> int | None:
        """记录一次人工审核决策。

        Args:
            original_query:   原始输入曲名
            suggested_match:  AI 建议匹配
            ai_confidence:    AI 置信度
            human_decision:   人工决策（'approved' | 'edited' | 'rejected'）
            human_correction: 人工修正后的曲名（仅 edited 时）
            ai_reason:        AI 推理理由
            reviewer:         审核人标识
            session_id:       匹配会话 ID

        Returns:
            新审核记录 ID
        """
        return self.insert({
            "original_query": original_query,
            "suggested_match": suggested_match,
            "ai_confidence": ai_confidence,
            "ai_reason": ai_reason,
            "human_decision": human_decision,
            "human_correction": human_correction,
            "reviewer": reviewer,
            "session_id": session_id,
        })

    def search_similar(self, query: str, limit: int = 5) -> list[dict]:
        """查询与当前输入相似的历史审核记录。

        用于向 AI 推理提供上下文（"上次这个人名被修正为 X"）。

        Args:
            query: 原始输入曲名
            limit: 最大返回数

        Returns:
            相似历史审核记录列表
        """
        return self.search(query, limit=limit)

    def get_stats(self, session_id: str = None) -> dict:
        """获取审核统计。

        Args:
            session_id: 可选，按会话过滤

        Returns:
            {"total": N, "approved": N, "edited": N, "rejected": N, "pending": N}
        """
        if session_id:
            where = "WHERE session_id = ?"
            params = (session_id,)
        else:
            where = ""
            params = ()

        stats = {"total": 0, "approved": 0, "edited": 0, "rejected": 0, "pending": 0}

        rows = self.db.fetchall(
            f"SELECT human_decision, COUNT(*) as cnt FROM reviews {where} GROUP BY human_decision",
            params,
        )
        for r in rows:
            stats[r["human_decision"]] = r["cnt"]
            stats["total"] += r["cnt"]

        return stats

    def get_pending_reviews(self, session_id: str = None) -> list[dict]:
        """获取待审核记录。

        Args:
            session_id: 可选，按会话过滤

        Returns:
            待审核记录列表
        """
        if session_id:
            return self.db.fetchall(
                "SELECT * FROM reviews WHERE human_decision = 'pending' AND session_id = ?",
                (session_id,),
            )
        else:
            return self.db.fetchall(
                "SELECT * FROM reviews WHERE human_decision = 'pending'"
            )
