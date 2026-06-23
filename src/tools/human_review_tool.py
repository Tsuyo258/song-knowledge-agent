"""
Human Review Tool — 人工审核工具

提供 CLI 交互式审核界面。此工具在 Phase 6 中会与 review/cli_reviewer.py 集成。
当前为骨架实现，委托给 MemoryManager.record_review()。

失败策略：审核超时（如运营离线）时草稿保留在待审队列，不自动通过，不丢失。
对应 PRD 6.1: Human Review Tool
"""
from src.tools.base_tool import BaseTool, ToolResult
from src.memory.memory_manager import MemoryManager


class HumanReviewTool(BaseTool):
    """人工审核工具"""

    def __init__(self):
        self._memory = MemoryManager()

    @property
    def name(self) -> str:
        return "human_review"

    def execute(
        self,
        original_query: str,
        suggested_match: str,
        ai_confidence: float,
        ai_reason: str = "",
        session_id: str = "",
        **kwargs,
    ) -> ToolResult:
        """提交审核项。

        此方法将审核项标记为 pending，等待后续 CLIReviewer 处理。
        实际的交互式审核在 review/cli_reviewer.py 中完成。

        Args:
            original_query:   原始输入曲名
            suggested_match:  AI 建议匹配
            ai_confidence:    AI 置信度
            ai_reason:        AI 推理理由
            session_id:       会话 ID

        Returns:
            ToolResult: success with review data
        """
        if not original_query:
            return ToolResult("error", None, 0.0, "original_query is required")

        try:
            # 写入 pending 状态的审核记录
            review_id = self._memory.reviews.insert({
                "original_query": original_query,
                "suggested_match": suggested_match,
                "ai_confidence": ai_confidence,
                "ai_reason": ai_reason,
                "human_decision": "pending",
                "human_correction": "",
                "reviewer": "",
                "session_id": session_id,
            })

            return ToolResult(
                "needs_review",
                {
                    "review_id": review_id,
                    "original_query": original_query,
                    "suggested_match": suggested_match,
                    "ai_confidence": ai_confidence,
                    "ai_reason": ai_reason,
                },
                ai_confidence,
                f"review queued (id={review_id})"
            )

        except Exception as e:
            return ToolResult("error", None, 0.0, f"review tool failed: {e}")
