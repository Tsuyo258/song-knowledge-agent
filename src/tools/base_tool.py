"""
Base Tool — 抽象工具基类

所有 Tool 继承此基类，提供统一接口和自动审计日志。
"""
import time
from abc import ABC, abstractmethod
from typing import Any, NamedTuple


class ToolResult(NamedTuple):
    """工具执行结果"""
    status: str         # 'success' | 'error' | 'needs_review' | 'not_found'
    data: Any           # 返回数据
    confidence: float   # 0.0 ~ 1.0
    message: str = ""   # 附加信息


class BaseTool(ABC):
    """抽象工具基类

    子类只需实现 execute() 方法，__call__() 自动处理审计日志和计时。
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """工具名称（用于审计日志和日志输出）"""
        ...

    @abstractmethod
    def execute(self, **kwargs) -> ToolResult:
        """执行工具逻辑。子类必须实现。

        Returns:
            ToolResult: 执行结果
        """
        ...

    def __call__(self, **kwargs) -> ToolResult:
        """调用工具。自动审计日志和计时。

        子类不应覆写此方法——覆写 execute() 即可。
        """
        start = time.perf_counter()
        try:
            result = self.execute(**kwargs)
            duration_ms = int((time.perf_counter() - start) * 1000)
            self._audit(kwargs, result, duration_ms)
            return result
        except Exception as e:
            duration_ms = int((time.perf_counter() - start) * 1000)
            error_result = ToolResult("error", None, 0, str(e))
            self._audit(kwargs, error_result, duration_ms)
            return error_result

    def _audit(self, input_kwargs: dict, result: ToolResult, duration_ms: int):
        """写入审计日志。"""
        try:
            from src.storage.audit_logger import AuditLogger
            AuditLogger.log_tool_call(
                tool_name=self.name,
                input_kwargs=input_kwargs,
                result=result,
                duration_ms=duration_ms,
            )
        except Exception:
            pass  # 审计日志失败不阻断工具调用
