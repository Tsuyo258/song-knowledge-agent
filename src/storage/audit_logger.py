"""
审计日志记录器

每次 Tool 调用和 Agent 阶段切换时记录审计日志。
所有日志写入 audit_log 表。
"""
import json
import time
from src.storage.database import Database


class AuditLogger:
    """无状态审计日志记录器"""

    @staticmethod
    def log(
        agent_type: str,
        tool_name: str,
        action: str,
        input_data: dict | str = "",
        output_data: dict | str = "",
        status: str = "success",
        duration_ms: int = 0,
    ):
        """写入一条审计日志。

        Args:
            agent_type:  Agent 类型（'song_matching' | 'onboarding' | 'build' | 'migration'）
            tool_name:   工具名（可为空字符串）
            action:      动作描述
            input_data:  输入数据（dict 会自动序列化为 JSON）
            output_data: 输出数据（dict 会自动序列化为 JSON）
            status:      状态（'success' | 'error'）
            duration_ms: 耗时（毫秒）
        """
        if isinstance(input_data, dict):
            input_data = json.dumps(input_data, ensure_ascii=False, default=str)
        if isinstance(output_data, dict):
            output_data = json.dumps(output_data, ensure_ascii=False, default=str)

        try:
            db = Database.get()
            db.insert(
                """INSERT INTO audit_log
                   (agent_type, tool_name, action, input_data, output_data, status, duration_ms)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (agent_type, tool_name, action, str(input_data), str(output_data), status, duration_ms),
            )
        except Exception:
            # 审计日志写入失败不阻断主流程
            pass

    @staticmethod
    def log_tool_call(tool_name: str, input_kwargs: dict, result, duration_ms: int):
        """记录一次 Tool 调用的便捷方法。

        Args:
            tool_name:    工具名
            input_kwargs: 调用参数
            result:       ToolResult 实例或 dict
            duration_ms:  耗时
        """
        from src.tools.base_tool import ToolResult

        if isinstance(result, ToolResult):
            status = result.status
            output = {"status": result.status, "data": result.data, "confidence": result.confidence, "message": result.message}
        elif isinstance(result, dict):
            status = result.get("status", "success")
            output = result
        else:
            status = "success"
            output = str(result)

        AuditLogger.log(
            agent_type="agent",
            tool_name=tool_name,
            action=f"tool_call:{tool_name}",
            input_data=input_kwargs,
            output_data=output,
            status=status,
            duration_ms=duration_ms,
        )
