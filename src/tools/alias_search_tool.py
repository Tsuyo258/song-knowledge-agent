"""
Alias Search Tool — 别名检索工具

在 Alias Memory 中做大小写不敏感的精确查找。
命中返回标准曲名（confidence 1.0），未命中返回 not_found。
失败策略：查询异常时视为未命中，自动降级进入 Song Search Tool 路径。

对应 PRD 6.1: Alias Search Tool
"""
from src.tools.base_tool import BaseTool, ToolResult
from src.memory.alias_memory import AliasMemory


class AliasSearchTool(BaseTool):
    """别名检索工具"""

    def __init__(self):
        self._alias_memory = AliasMemory()

    @property
    def name(self) -> str:
        return "alias_search"

    def execute(self, query: str, **kwargs) -> ToolResult:
        """在别名记忆中查找原始曲名。

        Args:
            query: 原始曲名字符串（已清洗）

        Returns:
            ToolResult:
                success:  data=标准曲名, confidence=1.0
                not_found: data=None, confidence=0
        """
        if not query:
            return ToolResult("not_found", None, 0.0, "empty query")

        try:
            canonical = self._alias_memory.get_canonical(query)
            if canonical:
                return ToolResult("success", canonical, 1.0, f"alias resolved: {query} -> {canonical}")

            return ToolResult("not_found", None, 0.0, f"no alias found for: {query}")

        except Exception as e:
            # 失败降级：视为未命中，由调用者走 Song Search Tool
            return ToolResult("not_found", None, 0.0, f"alias search failed: {e}")
