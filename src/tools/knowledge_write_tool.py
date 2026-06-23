"""
Knowledge Write Tool — 知识写入工具

将人工批准后的曲目元数据草稿写入 SQLite 数据库。
只接受「已批准」的草稿作为输入——Agent 本身没有直接写库权限。

失败策略：写入冲突时回滚，记录冲突日志，提示人工二次确认。
对应 PRD 6.1: Knowledge Write Tool
"""
from src.tools.base_tool import BaseTool, ToolResult
from src.memory.memory_manager import MemoryManager


class KnowledgeWriteTool(BaseTool):
    """知识写入工具"""

    def __init__(self):
        self._memory = MemoryManager()

    @property
    def name(self) -> str:
        return "knowledge_write"

    def execute(self, draft: dict, approved: bool = False, **kwargs) -> ToolResult:
        """写入曲目知识库。

        安全约束：approved 必须为 True 才能写入。
        这是 Human-in-the-Loop 在工具层的落地——Agent 不能绕过人工审批。

        Args:
            draft: {
                "name": str,              # 标准曲名（必填）
                "bv_id": str,             # BV号
                "time_period": str,       # 时间段
                "aliases": list[str],     # 别名列表
                "source_file": str,       # 来源文件
                "confirmed_by": str,      # 确认人
            }
            approved: 是否已经人工批准（必须为 True）

        Returns:
            ToolResult:
                success: data={"song_id": N, "aliases_added": M}
                error:   写入失败原因
        """
        if not approved:
            return ToolResult(
                "error", None, 0.0,
                "KnowledgeWrite requires human approval. Set approved=True."
            )

        name = draft.get("name", "").strip()
        if not name:
            return ToolResult("error", None, 0.0, "song name is required")

        try:
            bv_id = draft.get("bv_id", "")
            time_period = draft.get("time_period", "")
            source_file = draft.get("source_file", "")
            confirmed_by = draft.get("confirmed_by", "")

            # 检查冲突
            if self._memory.songs.exists(name, bv_id):
                existing = self._memory.get_song_by_name(name)
                return ToolResult(
                    "error", existing, 0.0,
                    f"song already exists: {name} (BV: {bv_id})"
                )

            # 写入曲目
            song_id = self._memory.insert_song(
                name=name,
                bv_id=bv_id,
                time_period=time_period,
                source_file=source_file,
                added_by="agent_v2",
                confirmed_by=confirmed_by,
            )

            if song_id is None:
                return ToolResult("error", None, 0.0, f"insert failed (conflict): {name}")

            # 写入别名
            aliases_added = 0
            for alias in draft.get("aliases", []):
                if alias and alias != name:
                    ok = self._memory.learn_alias(
                        alias=alias,
                        canonical_name=name,
                        source="human",
                        confidence=1.0,
                    )
                    if ok:
                        aliases_added += 1

            return ToolResult(
                "success",
                {"song_id": song_id, "aliases_added": aliases_added},
                1.0,
                f"song inserted: {name} (id={song_id})"
            )

        except Exception as e:
            return ToolResult("error", None, 0.0, f"knowledge write failed: {e}")
