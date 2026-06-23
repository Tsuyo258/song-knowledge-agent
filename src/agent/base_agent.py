"""
Base Agent — 抽象 Agent 基类

实现标准 7 阶段 Agent 循环模板：
Perception → Planning → Tool Use → Reasoning → Decision → Memory Update → Action

子类覆写各阶段的 _ 方法即可定制 Agent 行为。
基类负责：审计日志、计时、阶段追踪、错误恢复。
"""
import time
from abc import ABC, abstractmethod
from src.storage.audit_logger import AuditLogger


class BaseAgent(ABC):
    """抽象 Agent 基类 — 7 阶段循环模板"""

    def __init__(self, name: str):
        self.name = name
        self.stage = None
        self.context = {}       # 共享状态，各阶段通过 context 通信
        self._start_time = None
        self._finished = False

    # ================================================================
    # 公共入口
    # ================================================================

    def run(self, task: dict) -> dict:
        """执行 Agent 主循环。

        Args:
            task: 任务描述，如 {"input_file": "..."}

        Returns:
            执行结果 dict，结构由子类的 _produce_output() 定义
        """
        self.context = {"task": task, "start_time": time.time()}
        self._start_time = time.time()
        self._finished = False

        AuditLogger.log(
            agent_type=self.name,
            tool_name="",
            action="agent_start",
            input_data=task,
        )

        try:
            while not self._is_finished():
                self._transition("perception")
                self._perceive()

                if self._is_finished():
                    break

                self._transition("planning")
                self._plan()

                self._transition("tool_use")
                self._use_tools()

                self._transition("reasoning")
                self._reason()

                self._transition("decision")
                self._decide()

                self._transition("memory_update")
                self._update_memory()

                self._transition("action")
                self._act()

        except Exception as e:
            AuditLogger.log(
                agent_type=self.name,
                tool_name="",
                action="agent_error",
                input_data={"stage": self.stage},
                output_data={"error": str(e)},
                status="error",
            )
            self.context["error"] = str(e)

        result = self._produce_output()
        self._finalize(result)

        return result

    def _transition(self, stage: str):
        """记录阶段切换。"""
        prev = self.stage
        self.stage = stage
        AuditLogger.log(
            agent_type=self.name,
            tool_name="",
            action=f"stage_transition",
            input_data={"from": prev, "to": stage},
            status="success",
        )

    # ================================================================
    # 子类必须实现的抽象方法（7 阶段）
    # ================================================================

    @abstractmethod
    def _is_finished(self) -> bool:
        """判断 Agent 是否应终止循环。"""
        ...

    @abstractmethod
    def _perceive(self):
        """感知阶段：解析输入，提取结构化信号。"""
        ...

    @abstractmethod
    def _plan(self):
        """规划阶段：决定工具调用顺序与策略。"""
        ...

    @abstractmethod
    def _use_tools(self):
        """工具调用阶段：执行规划好的工具链。"""
        ...

    @abstractmethod
    def _reason(self):
        """推理阶段：基于工具返回结果进行实体消歧或元数据推断。"""
        ...

    @abstractmethod
    def _decide(self):
        """决策阶段：依据置信度与业务规则做出分流判断。"""
        ...

    @abstractmethod
    def _update_memory(self):
        """记忆更新阶段：将本轮结果固化为可复用记忆。"""
        ...

    @abstractmethod
    def _act(self) -> dict:
        """执行阶段：对外部系统执行最终动作。"""
        ...

    # ================================================================
    # 可选覆写
    # ================================================================

    def _produce_output(self) -> dict:
        """产出最终结果。默认返回 context 中的 result。"""
        return self.context.get("result", {})

    def _finalize(self, result: dict):
        """Agent 完成后的清理工作。"""
        duration_ms = int((time.time() - self._start_time) * 1000) if self._start_time else 0
        AuditLogger.log(
            agent_type=self.name,
            tool_name="",
            action="agent_complete",
            output_data={"result_summary": str(result)[:200]},
            duration_ms=duration_ms,
        )
        self._finished = True
