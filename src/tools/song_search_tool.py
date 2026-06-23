"""
Song Search Tool — 曲目检索工具

两阶段检索：
1. 精确匹配（大小写敏感 + 不敏感）→ confidence 1.0
2. 模糊匹配（子串）→ 返回候选列表，confidence 0

失败策略：数据库连接失败时返回空列表，触发 unknown 状态。
对应 PRD 6.1: Song Search Tool
"""
from src.tools.base_tool import BaseTool, ToolResult
from src.memory.song_knowledge_memory import SongKnowledgeMemory


class SongSearchTool(BaseTool):
    """曲目检索工具"""

    def __init__(self):
        self._song_memory = SongKnowledgeMemory()

    @property
    def name(self) -> str:
        return "song_search"

    def execute(self, query: str, mode: str = "auto", limit: int = 50, **kwargs) -> ToolResult:
        """在曲目知识库中检索曲目。

        Args:
            query: 曲名字符串（已清洗或别名解析后）
            mode:  检索模式
                   - 'auto' (默认): 先精确后模糊
                   - 'exact': 仅精确匹配
                   - 'fuzzy': 仅模糊匹配
            limit: 模糊匹配时的最大候选数

        Returns:
            ToolResult:
                success (exact): data=dict 曲目完整信息, confidence=1.0
                success (fuzzy): data=list[str] 候选曲名列表, confidence=0
                not_found: data=[], confidence=0
        """
        if not query:
            return ToolResult("not_found", [], 0.0, "empty query")

        try:
            # Exact mode
            if mode in ("auto", "exact"):
                # 1a: 大小写敏感
                song = self._song_memory.search_exact(query)
                if song:
                    return ToolResult("success", song, 1.0, f"exact match: {query}")

                # 1b: 大小写不敏感
                song = self._song_memory.search_exact_insensitive(query)
                if song:
                    return ToolResult("success", song, 1.0, f"exact match (CI): {query}")

                if mode == "exact":
                    return ToolResult("not_found", [], 0.0, f"no exact match for: {query}")

            # Fuzzy mode
            if mode in ("auto", "fuzzy"):
                candidates = self._song_memory.get_candidates(query, limit)
                if candidates:
                    return ToolResult("success", candidates, 0.0,
                                      f"fuzzy candidates: {len(candidates)} items")

                return ToolResult("not_found", [], 0.0, f"no candidates for: {query}")

            return ToolResult("not_found", [], 0.0, f"unknown mode: {mode}")

        except Exception as e:
            # 失败降级：返回空列表，外部触发 unknown
            return ToolResult("not_found", [], 0.0, f"song search failed: {e}")
