"""
Song Matching Agent — 曲名匹配 Agent

完整的 7 阶段 Agent 闭环：
1. Perception:  解析输入 Excel，清洗曲名，构建 O(1) 精确匹配索引
2. Planning:    为每首歌规划匹配路径（纯本地 / 需要 AI）
3. Tool Use:    调用 AliasSearch → SongSearch → AI Match
4. Reasoning:   评估 AI 匹配结果的置信度与合理性
5. Decision:    >=0.85 自动通过 / 0.60-0.85 转审核 / <0.60 未知
6. Memory Update: 自动通过的别名学习入 Alias Memory
7. Action:      写入输出 Excel 文件，更新会话记录

对应 PRD 第三章：Song Matching Agent
"""
import os
import time
import pandas as pd
from datetime import datetime
from config import Config
from src.agent.base_agent import BaseAgent
from src.cleaner import clean_song_name
from src.memory.memory_manager import MemoryManager
from src.tools.alias_search_tool import AliasSearchTool
from src.tools.song_search_tool import SongSearchTool
from src.tools.memory_query_tool import MemoryQueryTool
from src.tools.human_review_tool import HumanReviewTool
from src.ai.client import get_client


class SongMatchingAgent(BaseAgent):
    """曲名匹配 Agent"""

    def __init__(self):
        super().__init__("song_matching")
        self.memory = MemoryManager()
        self.alias_tool = AliasSearchTool()
        self.song_tool = SongSearchTool()
        self.memory_query_tool = MemoryQueryTool()
        self.review_tool = HumanReviewTool()
        self.ai_client = get_client()

    # ================================================================
    # 0. 终止条件
    # ================================================================

    def _is_finished(self) -> bool:
        # 单次运行处理所有曲目，结束后即终止
        return self._finished

    # ================================================================
    # 1. Perception 感知
    # ================================================================

    def _perceive(self):
        """解析输入文件，清洗曲名，构建索引。"""
        input_file = self.context["task"]["input_file"]
        session_id = self.context["task"].get("session_id",
                         datetime.now().strftime("%Y%m%d_%H%M%S"))

        print(f"\n[Agent:Perception] Reading: {os.path.basename(input_file)}")

        # 读取输入文件
        df_input = pd.read_excel(input_file)
        raw_names = df_input.iloc[:, 0].dropna().tolist()

        # 清洗曲名
        cleaned_names = []
        for name in raw_names:
            cleaned = clean_song_name(str(name))
            if cleaned:
                cleaned_names.append({
                    "raw": str(name),
                    "clean": cleaned,
                })

        # 构建曲目知识库 O(1) 索引
        songs = self.memory.get_all_songs()
        exact_index = {}
        for s in songs:
            key = clean_song_name(s["name"])
            if key:
                exact_index[key] = s

        # 别名索引增强：将别名也加入 O(1) 索引
        aliases = self.memory.aliases.get_all_aliases()
        alias_map = {}
        for a in aliases:
            key = clean_song_name(a["alias"])
            if key:
                alias_map[key] = a["canonical_name"]

        self.context.update({
            "session_id": session_id,
            "raw_names": raw_names,
            "cleaned_names": cleaned_names,
            "exact_index": exact_index,
            "alias_map": alias_map,
            "results": [],
            "review_queue": [],
            "unknown_queue": [],
            "total": len(cleaned_names),
        })

        print(f"  [Agent:Perception] {len(cleaned_names)} songs loaded, "
              f"{len(exact_index)} songs in knowledge base, "
              f"{len(alias_map)} aliases")

    # ================================================================
    # 2. Planning 规划
    # ================================================================

    def _plan(self):
        """为每首歌制定匹配策略。"""
        # 策略已内置在 _match_one_song 中，此处为批量规划标记
        total = self.context["total"]
        print(f"\n[Agent:Planning] Matching {total} songs...\n")

    # ================================================================
    # 3. Tool Use 工具调用
    # ================================================================

    def _use_tools(self):
        """对每首歌执行工具调用链。"""
        cleaned_names = self.context["cleaned_names"]
        exact_index = self.context["exact_index"]
        alias_map = self.context["alias_map"]
        results = []

        for i, item in enumerate(cleaned_names, 1):
            raw = item["raw"]
            clean = item["clean"]
            print(f"  [{i}/{len(cleaned_names)}] {raw}")

            result = self._match_one_song(raw, clean, exact_index, alias_map, i)

            # 打印结果摘要
            status_icon = {
                "auto": "[AUTO]",
                "review": "[REVIEW]",
                "unknown": "[UNKNOWN]",
            }.get(result["status"], "[?]")

            matched = result.get("matched") or "NONE"
            conf = result.get("confidence", 0)
            print(f"    {status_icon} -> {matched} (confidence={conf:.2f})")

            results.append(result)

        self.context["results"] = results

    def _match_one_song(self, raw: str, clean: str,
                        exact_index: dict, alias_map: dict,
                        index: int) -> dict:
        """对单首歌执行完整工具链。

        工具调用顺序：
        1. AliasSearch → 别名解析
        2. O(1) dict 精确匹配 → confidence 1.0
        3. SongSearch exact → 数据库精确匹配
        4. SongSearch fuzzy → 候选列表
        5. MemoryQuery → 历史审核上下文
        6. AI Match → 语义推理
        """
        name_to_match = clean
        source = "local"

        # === Step 1: Alias Search ===
        alias_result = self.alias_tool(query=clean)
        if alias_result.status == "success":
            name_to_match = clean_song_name(alias_result.data)
            source = "alias"
            print(f"    [alias] resolved: {clean} -> {alias_result.data}")

        # === Step 2: O(1) Exact Match (dict lookup) ===
        if name_to_match in exact_index:
            song = exact_index[name_to_match]
            return self._make_result(raw, song["name"], 1.0, "auto", source)

        # Try original clean name if alias changed it
        if source == "alias" and clean in exact_index:
            song = exact_index[clean]
            return self._make_result(raw, song["name"], 1.0, "auto", "local")

        # === Step 3: SongSearch Exact (SQL) ===
        song_result = self.song_tool(query=name_to_match, mode="exact")
        if song_result.status == "success" and isinstance(song_result.data, dict):
            song = song_result.data
            return self._make_result(raw, song["name"], 1.0, "auto", "exact_db")

        # === Step 4: SongSearch Fuzzy ===
        candidates = []
        fuzzy_result = self.song_tool(query=name_to_match, mode="fuzzy")
        if fuzzy_result.status == "success":
            candidates = fuzzy_result.data if isinstance(fuzzy_result.data, list) else []

        if not candidates:
            # 没有任何候选 → unknown
            return self._make_result(raw, None, 0.0, "unknown", "not_found")

        # === Step 5: Memory Query (history context) ===
        history_records = []
        memory_result = self.memory_query_tool(query=clean)
        if memory_result.status == "success":
            history_records = memory_result.data if isinstance(memory_result.data, list) else []

        # === Step 6: AI Match ===
        print(f"    [AI] querying with {len(candidates)} candidates...")
        ai_result = self.ai_client.match_song(
            query=raw,  # 用原始输入（含大小写等信息）给 AI
            candidates=candidates,
            history_context=history_records,
        )

        return self._make_result(
            raw,
            ai_result.get("match"),
            ai_result.get("confidence", 0),
            "pending",  # will be decided in _decide
            "ai",
            reason=ai_result.get("reason", ""),
        )

    def _make_result(self, raw: str, matched: str | None, confidence: float,
                     status: str, source: str, reason: str = "") -> dict:
        """构建统一的匹配结果 dict。"""
        return {
            "original": raw,
            "matched": matched if matched and matched != "NOT_FOUND" else None,
            "confidence": confidence,
            "status": status,     # 'auto' | 'review' | 'unknown'
            "source": source,     # 'local' | 'alias' | 'exact_db' | 'ai' | 'not_found'
            "reason": reason,
        }

    # ================================================================
    # 4. Reasoning 推理
    # ================================================================

    def _reason(self):
        """评估 AI 结果质量，标记需要注意的项。"""
        results = self.context["results"]

        for r in results:
            if r["status"] != "pending":
                continue

            # AI 匹配的合理性检查
            matched = r.get("matched")
            confidence = r.get("confidence", 0)
            original = r.get("original", "")

            # 检查1: AI 返回了有效的 match
            if matched:
                # 验证 match 是否在 knowledge base 中
                song = self.memory.get_song_by_name(matched)
                if not song:
                    # AI 匹配到的名称不在知识库中（resp_parser 已处理，此处二次确认）
                    r["matched"] = None
                    r["confidence"] = 0
                    r["reason"] = (r.get("reason", "") +
                                   " [validated: match not in KB]").strip()

            # 检查2: 置信度与匹配质量的一致性
            if confidence >= 0.85 and not matched:
                r["confidence"] = 0.60  # 降级

        self.context["results"] = results

    # ================================================================
    # 5. Decision 决策
    # ================================================================

    def _decide(self):
        """置信度分流决策。

        >= CONFIDENCE_AUTO (0.85):  auto_accept
        >= CONFIDENCE_REVIEW (0.60): send_to_review
        < CONFIDENCE_REVIEW:        unknown
        """
        results = self.context["results"]
        review_queue = []
        unknown_queue = []

        for r in results:
            if r["status"] != "pending":
                # 已在工具调用阶段决定了（local匹配）
                if r["status"] == "auto" and r["matched"]:
                    pass  # already auto
                continue

            confidence = r.get("confidence", 0)
            matched = r.get("matched")

            if confidence >= Config.CONFIDENCE_AUTO and matched:
                r["status"] = "auto"
            elif confidence >= Config.CONFIDENCE_REVIEW and matched:
                r["status"] = "review"
                review_queue.append(r)
            else:
                r["status"] = "unknown"
                unknown_queue.append(r)

        self.context["review_queue"] = review_queue
        self.context["unknown_queue"] = unknown_queue

        # 统计
        auto_count = sum(1 for r in results if r["status"] == "auto")
        print(f"\n[Agent:Decision] auto={auto_count}, "
              f"review={len(review_queue)}, unknown={len(unknown_queue)}")

    # ================================================================
    # 6. Memory Update 记忆更新
    # ================================================================

    def _update_memory(self):
        """将自动通过的匹配结果学入 Alias Memory。

        学习条件：
        - status == 'auto'
        - matched 与原始输入不同（否则没有必要学）
        - source 为 'ai' 时用较低的 confidence (0.8)
        """
        results = self.context["results"]
        learned = 0

        for r in results:
            if r["status"] != "auto":
                continue

            original = r.get("original", "")
            matched = r.get("matched", "")
            source = r.get("source", "ai")
            confidence = r.get("confidence", 1.0)

            if not original or not matched:
                continue

            # 清洗后的名字相同则不学
            if clean_song_name(original) == clean_song_name(matched):
                continue

            # AI 来源的用较低的 learning confidence
            learn_conf = 0.8 if source == "ai" else 1.0

            ok = self.memory.learn_alias(
                alias=clean_song_name(original),
                canonical_name=matched,
                source=source,
                confidence=learn_conf,
            )
            if ok:
                learned += 1

        if learned > 0:
            print(f"  [Agent:Memory] Learned {learned} new aliases")

        # 也提交审核队列到 review_memory（pending 状态）
        session_id = self.context.get("session_id", "")
        for r in self.context["review_queue"]:
            result = self.review_tool(
                original_query=r["original"],
                suggested_match=r.get("matched", "NOT_FOUND"),
                ai_confidence=r.get("confidence", 0),
                ai_reason=r.get("reason", ""),
                session_id=session_id,
            )
            r["review_id"] = result.data.get("review_id") if result.data else None

    # ================================================================
    # 7. Action 执行
    # ================================================================

    def _act(self):
        """写入输出文件，更新会话记录。"""
        session_id = self.context.get("session_id", "")
        input_file = self.context["task"]["input_file"]
        base_name = os.path.splitext(os.path.basename(input_file))[0]
        results = self.context["results"]
        out_dir = Config.PATHS["match_output"]
        os.makedirs(out_dir, exist_ok=True)

        # 分类收集结果
        auto_matched = [r for r in results if r["status"] == "auto"]
        review_items = [r for r in results if r["status"] == "review"]
        unknown_items = [r for r in results if r["status"] == "unknown"]

        # 补充曲目详细信息（BV号、时间段）
        auto_matched = self._enrich_results(auto_matched)
        review_items = self._enrich_results(review_items)
        unknown_items = self._enrich_results(unknown_items)

        # 写入 Excel 文件
        if auto_matched:
            df_auto = pd.DataFrame(auto_matched)
            path = os.path.join(out_dir, f"matched_auto_{base_name}.xlsx")
            df_auto.to_excel(path, index=False)
            print(f"  [Agent:Action] Auto-matched: {path} ({len(auto_matched)} songs)")

        if review_items:
            df_review = pd.DataFrame(review_items)
            path = os.path.join(out_dir, f"doubt_review_{base_name}.xlsx")
            df_review.to_excel(path, index=False)
            print(f"  [Agent:Action] Needs review: {path} ({len(review_items)} songs)")

        if unknown_items:
            df_unknown = pd.DataFrame(unknown_items)
            path = os.path.join(out_dir, f"unknown_{base_name}.xlsx")
            df_unknown.to_excel(path, index=False)
            print(f"  [Agent:Action] Unknown: {path} ({len(unknown_items)} songs)")

        # 更新会话记录
        self._update_session(session_id, input_file, len(results),
                             len(auto_matched), len(review_items), len(unknown_items))

        # 存储结果到 context
        self.context["result"] = {
            "session_id": session_id,
            "total": len(results),
            "auto_accepted": len(auto_matched),
            "sent_to_review": len(review_items),
            "unknown": len(unknown_items),
            "results": results,
        }

        # 标记完成
        self._finished = True

    def _enrich_results(self, items: list[dict]) -> list[dict]:
        """用曲目数据库中的完整信息补充匹配结果。"""
        enriched = []
        for r in items:
            entry = {
                "原始输入": r["original"],
                "匹配曲名": r.get("matched") or "",
                "置信度": r.get("confidence", 0),
                "来源": r.get("source", ""),
                "状态": r["status"],
                "推理理由": r.get("reason", ""),
            }
            # 补充 BV号、时间段
            matched = r.get("matched")
            if matched:
                song = self.memory.get_song_by_name(matched)
                if song:
                    entry["BV号"] = song.get("bv_id", "")
                    entry["时间段"] = song.get("time_period", "")
            enriched.append(entry)
        return enriched

    def _update_session(self, session_id: str, input_file: str,
                        total: int, auto: int, review: int, unknown: int):
        """写入或更新 match_sessions 表。"""
        try:
            db = self.memory.songs.db
            existing = db.fetchone("SELECT id FROM match_sessions WHERE id = ?", (session_id,))
            if existing:
                db.update(
                    """UPDATE match_sessions
                       SET auto_accepted=?, sent_to_review=?, unknown=?,
                           completed_at=datetime('now','localtime')
                       WHERE id=?""",
                    (auto, review, unknown, session_id),
                )
            else:
                db.insert(
                    """INSERT INTO match_sessions
                       (id, input_file, total_songs, auto_accepted, sent_to_review, unknown)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (session_id, input_file, total, auto, review, unknown),
                )
        except Exception as e:
            print(f"  [Agent:Action] Session update failed: {e}")

    # ================================================================
    # 输出
    # ================================================================

    def _produce_output(self) -> dict:
        return self.context.get("result", {})

    def get_review_queue(self) -> list[dict]:
        """获取待审核队列（供外部 CLIReviewer 使用）。"""
        return self.context.get("review_queue", [])

    def get_unknown_queue(self) -> list[dict]:
        """获取未知曲目队列（供 Onboarding Agent 使用）。"""
        return self.context.get("unknown_queue", [])
