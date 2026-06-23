"""
New Song Onboarding Agent — 新曲发现与入库 Agent

完整的 7 阶段 Agent 闭环：
1. Perception:  读取未知曲目列表
2. Planning:    为每首未知曲目规划信息搜集路径
3. Tool Use:    Metadata Search + Feature Extract
4. Reasoning:   评估推断结果的可信度
5. Decision:    提交人工审批
6. Memory Update: 别名 + 知识库写入
7. Action:      更新审计日志

对应 PRD 第四章：New Song Onboarding Agent
"""
import os
from src.agent.base_agent import BaseAgent
from src.memory.memory_manager import MemoryManager
from src.tools.knowledge_write_tool import KnowledgeWriteTool
from src.ai.client import get_client
from src.review.cli_reviewer import CLIReviewer


class OnboardingAgent(BaseAgent):
    """新曲发现与入库 Agent"""

    def __init__(self):
        super().__init__("onboarding")
        self.memory = MemoryManager()
        self.knowledge_tool = KnowledgeWriteTool()
        self.ai_client = get_client()
        self.reviewer = CLIReviewer()

    # ================================================================
    # 0. 终止条件
    # ================================================================

    def _is_finished(self) -> bool:
        return self._finished

    # ================================================================
    # 1. Perception 感知
    # ================================================================

    def _perceive(self):
        """读取未知曲目列表。"""
        unknown_songs = self.context["task"].get("unknown_songs", [])
        session_id = self.context["task"].get("session_id", "")

        print(f"\n[Onboarding:Perception] {len(unknown_songs)} unknown songs")

        # 提取曲名
        items = []
        for s in unknown_songs:
            name = s.get("原始输入", "") or s.get("original", "") or s.get("曲名", "")
            if name:
                items.append({"name": str(name), "source": s})

        self.context.update({
            "session_id": session_id,
            "items": items,
            "results": [],
            "total": len(items),
        })

    # ================================================================
    # 2. Planning 规划
    # ================================================================

    def _plan(self):
        total = self.context["total"]
        print(f"[Onboarding:Planning] Processing {total} unknown songs\n")

    # ================================================================
    # 3. Tool Use 工具调用
    # ================================================================

    def _use_tools(self):
        """为每首未知曲目搜集信息并生成草稿。"""
        items = self.context["items"]
        drafts = []

        for i, item in enumerate(items, 1):
            name = item["name"]
            print(f"  [{i}/{len(items)}] Onboarding: {name}")

            # Step 1: AI 特征推断
            print(f"    [AI] Extracting features...")
            features = self.ai_client.extract_song_features(name)

            # Step 2: 在已有知识库中检查相似曲目
            candidates = self.memory.get_candidates(name, limit=10)

            draft = {
                "name": features.get("title_standard", name),
                "original_input": name,
                "aliases": features.get("aliases", []),
                "bv_id": "",
                "time_period": "",
                "bpm_range": features.get("bpm_range", []),
                "style_tags": features.get("style_tags", []),
                "source_work": features.get("source_work", ""),
                "key_timestamps": features.get("key_timestamps", []),
                "confidence_note": features.get("confidence_note", ""),
                "similar_in_kb": candidates,
            }

            drafts.append(draft)

        self.context["drafts"] = drafts

    # ================================================================
    # 4. Reasoning 推理
    # ================================================================

    def _reason(self):
        """评估 AI 推断质量。"""
        drafts = self.context["drafts"]

        for d in drafts:
            note = d.get("confidence_note", "")
            has_aliases = bool(d.get("aliases"))
            has_bpm = bool(d.get("bpm_range"))
            has_tags = bool(d.get("style_tags"))
            has_source = bool(d.get("source_work"))

            # 质量评分（简单启发式）
            quality_score = sum([has_aliases, has_bpm, has_tags, has_source])

            d["quality_score"] = quality_score
            d["quality_label"] = {
                4: "high",
                3: "medium",
                2: "low",
                1: "minimal",
                0: "none",
            }.get(quality_score, "none")

    # ================================================================
    # 5. Decision 决策
    # ================================================================

    def _decide(self):
        """提交人工审批。

        所有草稿都需人工审批才能写入——Agent 没有自动写库权限。
        """
        drafts = self.context["drafts"]
        approved_drafts = []
        rejected_drafts = []

        if not drafts:
            print("[Onboarding:Decision] No drafts to review.")
            self._finished = True
            return

        print(f"\n[Onboarding:Decision] {len(drafts)} drafts pending human approval\n")

        # 构建审核项
        review_items = []
        for d in drafts:
            review_items.append({
                "original": d["original_input"],
                "ai_suggestion": d["name"],
                "confidence": d.get("quality_score", 0) / 4.0,  # 归一化到 0-1
                "ai_reason": (
                    f"aliases={d.get('aliases', [])} "
                    f"bpm={d.get('bpm_range', [])} "
                    f"tags={d.get('style_tags', [])} "
                    f"source={d.get('source_work', '')} "
                    f"note={d.get('confidence_note', '')}"
                ),
            })

        # 交互式审核
        decisions = self.reviewer.review_batch(review_items)

        for draft, decision in zip(drafts, decisions):
            if decision["decision"] == "approved":
                draft["confirmed_by"] = "human_approved"
                approved_drafts.append(draft)

            elif decision["decision"] == "edited":
                draft["name"] = decision.get("corrected_name", draft["name"])
                draft["confirmed_by"] = "human_edited"
                approved_drafts.append(draft)

            elif decision["decision"] == "rejected":
                draft["confirmed_by"] = "human_rejected"
                rejected_drafts.append(draft)

            else:  # skipped
                pass

        self.context["approved_drafts"] = approved_drafts
        self.context["rejected_drafts"] = rejected_drafts

        print(f"\n[Onboarding:Decision] approved={len(approved_drafts)}, "
              f"rejected={len(rejected_drafts)}")

    # ================================================================
    # 6. Memory Update 记忆更新
    # ================================================================

    def _update_memory(self):
        """将批准后的草稿写入知识库。"""
        approved = self.context.get("approved_drafts", [])
        session_id = self.context.get("session_id", "")
        written = 0

        for draft in approved:
            result = self.knowledge_tool(
                draft={
                    "name": draft["name"],
                    "bv_id": draft.get("bv_id", ""),
                    "time_period": draft.get("time_period", ""),
                    "aliases": draft.get("aliases", []),
                    "source_file": "onboarding",
                    "confirmed_by": draft.get("confirmed_by", ""),
                },
                approved=True,
            )

            if result.status == "success":
                written += 1

                # 同时学习别名映射
                for alias in draft.get("aliases", []):
                    self.memory.learn_alias(
                        alias=alias,
                        canonical_name=draft["name"],
                        source="human",
                        confidence=1.0,
                    )

                # 原始输入 → 标准曲名 的映射
                original = draft.get("original_input", "")
                if original and original.lower() != draft["name"].lower():
                    self.memory.learn_alias(
                        alias=original,
                        canonical_name=draft["name"],
                        source="human",
                        confidence=1.0,
                    )

                # 记录审核
                self.memory.record_review(
                    original_query=draft.get("original_input", ""),
                    suggested_match=draft["name"],
                    ai_confidence=draft.get("quality_score", 0) / 4.0,
                    human_decision=draft.get("confirmed_by", "approved"),
                    human_correction=draft["name"],
                    session_id=session_id,
                )
            else:
                print(f"  [Onboarding:Memory] Write failed for {draft['name']}: "
                      f"{result.message}")

        if written > 0:
            print(f"  [Onboarding:Memory] {written} songs written to knowledge base")

        self.context["written_count"] = written

    # ================================================================
    # 7. Action 执行
    # ================================================================

    def _act(self):
        approved_count = len(self.context.get("approved_drafts", []))
        rejected_count = len(self.context.get("rejected_drafts", []))
        written = self.context.get("written_count", 0)

        print(f"\n[Onboarding:Action] Summary: "
              f"{written} written, {rejected_count} rejected")

        self.context["result"] = {
            "total": self.context.get("total", 0),
            "approved": approved_count,
            "written": written,
            "rejected": rejected_count,
        }

        self._finished = True

    # ================================================================
    # 交互式手动输入模式
    # ================================================================

    def run_interactive(self):
        """手动输入新曲目（不依赖 unknown Excel 文件）。"""
        print("\n=== 手动录入新曲目 ===")
        print("输入曲目信息，空行表示结束。\n")

        items = []
        while True:
            name = input("曲名（必填，空行结束）: ").strip()
            if not name:
                break

            bv = input("BV号（可选）: ").strip()
            aliases_input = input("别名（逗号分隔，可选）: ").strip()
            aliases = [a.strip() for a in aliases_input.split(",") if a.strip()] if aliases_input else []

            items.append({
                "name": name,
                "original_input": name,
                "aliases": aliases,
                "bv_id": bv,
                "time_period": "",
            })
            print(f"  -> Added: {name}\n")

        if not items:
            print("没有录入新曲目。")
            return

        session_id = ""
        drafts = []

        for item in items:
            # 检查是否已存在
            existing = self.memory.get_song_by_name(item["name"])
            if existing:
                print(f"  [Skip] Already exists: {item['name']}")
                continue

            drafts.append(item)

        if not drafts:
            print("所有曲目已存在。")
            return

        print(f"\n{drafts} drafts to write. Approve?")

        for d in drafts:
            result = self.knowledge_tool(
                draft={
                    "name": d["name"],
                    "bv_id": d.get("bv_id", ""),
                    "time_period": d.get("time_period", ""),
                    "aliases": d.get("aliases", []),
                    "source_file": "manual",
                    "confirmed_by": "manual_input",
                },
                approved=True,
            )

            if result.status == "success":
                print(f"  [OK] Written: {d['name']}")

                for alias in d.get("aliases", []):
                    self.memory.learn_alias(
                        alias=alias,
                        canonical_name=d["name"],
                        source="human",
                        confidence=1.0,
                    )
            else:
                print(f"  [FAIL] {d['name']}: {result.message}")

        print(f"\n✅ Manual onboarding complete: {len(drafts)} songs")
