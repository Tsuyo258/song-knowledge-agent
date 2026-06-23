"""
Memory Query Tool — 历史记忆查询工具

查询 Review Memory 中与当前输入相似的历史审核记录。
用于向 AI 推理提供上下文，辅助消歧决策。

失败策略：记忆缺失返回空结果，不阻断主流程。
对应 PRD 6.1: Memory Query Tool
"""
from src.tools.base_tool import BaseTool, ToolResult
from src.memory.review_memory import ReviewMemory


class MemoryQueryTool(BaseTool):
    """历史记忆查询工具"""

    def __init__(self):
        self._review_memory = ReviewMemory()

    @property
    def name(self) -> str:
        return "memory_query"

    def execute(self, query: str, memory_type: str = "review", limit: int = 5, **kwargs) -> ToolResult:
        """查询历史记忆。

        Args:
            query:       查询键（原始曲名）
            memory_type: 记忆类型
                         - 'review': 查询审核记忆（默认）
                         - 'alias':  查询别名记忆
            limit:       最大返回数

        Returns:
            ToolResult:
                success: data=list[dict] 历史记录, confidence=N/A
                not_found: data=[], confidence=0
        """
        if not query:
            return ToolResult("not_found", [], 0.0, "empty query")

        try:
            if memory_type == "review":
                records = self._review_memory.search_similar(query, limit)
            elif memory_type == "alias":
                from src.memory.alias_memory import AliasMemory
                am = AliasMemory()
                records = am.search(query)
            else:
                return ToolResult("error", [], 0.0, f"unknown memory_type: {memory_type}")

            if records:
                return ToolResult("success", records, 0.0,
                                  f"found {len(records)} history records")

            return ToolResult("not_found", [], 0.0, "no history found")

        except Exception as e:
            # 记忆缺失不阻断主流程
            return ToolResult("not_found", [], 0.0, f"memory query failed: {e}")
