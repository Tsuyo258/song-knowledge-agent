"""
Memory Manager — 记忆管理器 Facade

统一协调三类 Memory 的读写操作，是 Agent 和 Tool 与记忆层的唯一交互入口。
隐藏底层多表查询的复杂性，对外提供高层语义接口。
"""
from src.memory.alias_memory import AliasMemory
from src.memory.song_knowledge_memory import SongKnowledgeMemory
from src.memory.review_memory import ReviewMemory


class MemoryManager:
    """记忆管理器 Facade"""

    def __init__(self):
        self.aliases = AliasMemory()
        self.songs = SongKnowledgeMemory()
        self.reviews = ReviewMemory()

    # ============================================================
    # 曲名解析（Alias + Song 联合查询）
    # ============================================================

    def resolve_name(self, raw_name: str) -> str:
        """解析曲名：优先通过别名记忆查找标准名。

        流程：
        1. 查别名记忆 → 若命中，返回标准名
        2. 若未命中，返回原始输入

        Args:
            raw_name: 原始曲名字符串（已清洗）

        Returns:
            解析后的标准曲名（或原始输入）
        """
        canonical = self.aliases.get_canonical(raw_name)
        return canonical if canonical else raw_name

    def resolve_and_match(self, raw_name: str) -> tuple[str | None, float, str]:
        """解析曲名并在曲目知识库中查找。

        流程：
        1. Alias Memory → 若命中，用标准名查 Song Memory
        2. Song Memory 精确匹配
        3. 若都未命中，返回 (None, 0, 'not_found')

        Args:
            raw_name: 原始曲名字符串（已清洗）

        Returns:
            (matched_name, confidence, source)
            - matched_name: 匹配到的标准曲名，或 None
            - confidence:   置信度（精确匹配 = 1.0）
            - source:       'alias' | 'exact' | 'not_found'
        """
        # Step 1: 别名解析
        canonical = self.aliases.get_canonical(raw_name)
        if canonical:
            # 验证标准名在知识库中
            song = self.songs.search_exact(canonical)
            if song:
                return (canonical, 1.0, "alias")

        # Step 2: 直接精确匹配
        song = self.songs.search_exact(raw_name)
        if song:
            return (song["name"], 1.0, "exact")

        # Step 3: 大小写不敏感匹配
        song = self.songs.search_exact_insensitive(raw_name)
        if song:
            return (song["name"], 1.0, "exact_ci")

        return (None, 0.0, "not_found")

    def get_candidates(self, name: str, limit: int = 50) -> list[str]:
        """获取候选曲名列表（用于 AI 匹配）。

        Args:
            name:  清洗后的曲名
            limit: 最大候选数

        Returns:
            候选曲名列表
        """
        return self.songs.get_candidates(name, limit)

    # ============================================================
    # 别名学习
    # ============================================================

    def learn_alias(
        self,
        alias: str,
        canonical_name: str,
        source: str = "auto",
        confidence: float = 0.8,
    ) -> bool:
        """学习新别名映射（Agent Flywheel 核心动作）。

        自动跳过以下情况：
        - alias 与 canonical_name 相同
        - alias 或 canonical_name 为空
        - 映射已存在

        Args:
            alias:          新别名
            canonical_name: 标准曲名（必须在 songs 表中存在）
            source:         来源（'auto' | 'ai' | 'human'）
            confidence:     置信度

        Returns:
            是否成功插入
        """
        return self.aliases.learn_alias(alias, canonical_name, source, confidence)

    # ============================================================
    # 审核记录
    # ============================================================

    def record_review(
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

        若人工编辑了曲名（edited），自动将修正结果学习为别名。

        Args:
            original_query:   原始输入曲名
            suggested_match:  AI 建议匹配
            ai_confidence:    AI 置信度
            human_decision:   'approved' | 'edited' | 'rejected'
            human_correction: 人工修正曲名（edited 时必填）
            ai_reason:        AI 推理理由
            reviewer:         审核人
            session_id:       会话 ID

        Returns:
            审核记录 ID
        """
        # 写入审核记录
        review_id = self.reviews.record_decision(
            original_query=original_query,
            suggested_match=suggested_match,
            ai_confidence=ai_confidence,
            human_decision=human_decision,
            human_correction=human_correction,
            ai_reason=ai_reason,
            reviewer=reviewer,
            session_id=session_id,
        )

        # 若人工编辑了曲名，学习此别名
        if human_decision == "edited" and human_correction:
            self.learn_alias(
                alias=original_query,
                canonical_name=human_correction,
                source="human",
                confidence=1.0,
            )

        # 若人工批准了 AI 建议，且建议与原始输入不同，学习别名
        if human_decision == "approved" and suggested_match:
            if original_query.lower() != suggested_match.lower():
                self.learn_alias(
                    alias=original_query,
                    canonical_name=suggested_match,
                    source="human",
                    confidence=1.0,
                )

        return review_id

    def search_past_reviews(self, query: str, limit: int = 5) -> list[dict]:
        """搜索历史审核记录（用于 AI 上下文注入）。"""
        return self.reviews.search_similar(query, limit)

    # ============================================================
    # 曲目 CRUD
    # ============================================================

    def insert_song(self, name: str, bv_id: str = "", time_period: str = "",
                    source_file: str = "", added_by: str = "agent_v2",
                    confirmed_by: str = "") -> int | None:
        """插入新曲目。

        Args:
            name:         标准曲名
            bv_id:        BV号
            time_period:  时间段
            source_file:  来源文件
            added_by:     添加者
            confirmed_by: 确认者

        Returns:
            新记录 ID
        """
        if self.songs.exists(name, bv_id):
            return None

        return self.songs.insert({
            "name": name,
            "bv_id": bv_id,
            "time_period": time_period,
            "source_file": source_file,
            "added_by": added_by,
            "confirmed_by": confirmed_by,
        })

    def get_song_by_name(self, name: str) -> dict | None:
        """按名称获取曲目。"""
        return self.songs.search_exact(name)

    def get_all_songs(self) -> list[dict]:
        """获取全部曲目。"""
        return self.songs.get_all()

    # ============================================================
    # 统计
    # ============================================================

    def get_memory_stats(self) -> dict:
        """获取记忆统计。

        Returns:
            {
                "total_songs": N,
                "total_aliases": M,
                "total_reviews": K,
                "alias_coverage": float,  # 别名覆盖率（有序名的曲目比例）
            }
        """
        row = self.songs.db.fetchone("SELECT COUNT(*) as cnt FROM songs")
        total_songs = row["cnt"] if row else 0

        row = self.aliases.db.fetchone("SELECT COUNT(*) as cnt FROM aliases")
        total_aliases = row["cnt"] if row else 0

        row = self.reviews.db.fetchone("SELECT COUNT(*) as cnt FROM reviews")
        total_reviews = row["cnt"] if row else 0

        alias_coverage = (total_aliases / total_songs * 100) if total_songs > 0 else 0.0

        return {
            "total_songs": total_songs,
            "total_aliases": total_aliases,
            "total_reviews": total_reviews,
            "alias_coverage": round(alias_coverage, 1),
        }
