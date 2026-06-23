"""
Prompt Templates — 集中管理所有 LLM Prompt

与 ai_match.py 的旧版 Prompt 保持语义一致，但增加：
- 历史上下文注入（来自 Review Memory）
- reason 字段（PRD 3.5 要求）
- 更严格的输出格式约束
"""
import json


def build_match_prompt(
    query: str,
    candidates: list[str],
    history_context: list[dict] = None,
) -> str:
    """构建曲名匹配 Prompt。

    Args:
        query:            原始输入曲名
        candidates:       候选曲目列表
        history_context:  历史审核记录（可选）

    Returns:
        格式化的 Prompt 字符串
    """
    candidate_text = ", ".join(candidates)

    history_block = ""
    if history_context:
        lines = []
        for h in history_context[:3]:  # 最多3条上下文
            original = h.get("original_query", "")
            decision = h.get("human_decision", "")
            correction = h.get("human_correction", "")
            suggested = h.get("suggested_match", "")
            if decision == "approved" and suggested:
                lines.append(f"  - '{original}' was matched to '{suggested}' (approved)")
            elif decision == "edited" and correction:
                lines.append(f"  - '{original}' was corrected to '{correction}' (edited)")
            elif decision == "rejected":
                lines.append(f"  - '{original}' was rejected (no match)")

        if lines:
            history_block = (
                "Historical review decisions for similar queries:\n"
                + "\n".join(lines)
                + "\n\n"
            )

    prompt = (
        "Task: Match the user's song name input to the most likely standard name "
        "from the candidate list.\n\n"
        f"{history_block}"
        "Rules:\n"
        "1. You MUST only return a name that exists in the candidate list, "
        "   or 'NOT_FOUND' if no reasonable match exists.\n"
        "2. Confidence is a float between 0.0 and 1.0:\n"
        "   - 0.85-1.0: Very confident match (exact alternative spelling or well-known alias)\n"
        "   - 0.60-0.85: Reasonable match (partial match, plausible variant)\n"
        "   - 0.0-0.60: Low confidence or no match\n"
        "3. Provide a brief reason for your decision.\n"
        "4. Consider: Japanese romaji/kanji/hiragana/katakana variants, Chinese translations, "
        "   community nicknames, spacing/punctuation differences.\n\n"
        f"Candidate list ({len(candidates)} songs):\n"
        f"{candidate_text}\n\n"
        f"User input: {query}\n\n"
        "Return ONLY valid JSON with no other text:\n"
        '{"match": "exact_candidate_name or NOT_FOUND", "confidence": 0.90, '
        '"reason": "brief explanation in Chinese or English"}'
    )

    return prompt


def build_onboarding_prompt(query: str, context: str = "") -> str:
    """构建新曲目特征推断 Prompt。

    Args:
        query:   曲名字符串
        context: 额外上下文

    Returns:
        格式化的 Prompt 字符串
    """
    context_block = f"\nAdditional context: {context}\n" if context else ""

    prompt = (
        "Task: Analyze the following song name and extract structured metadata. "
        "Only include information you are reasonably confident about. "
        "If you don't know a field, leave it empty/null.\n\n"
        f"Song name: {query}{context_block}\n"
        "Return ONLY valid JSON with no other text:\n"
        "{\n"
        '  "title_standard": "canonical name in original language",\n'
        '  "aliases": ["alternative_name1", "alternative_name2"],\n'
        '  "bpm_range": [min_bpm, max_bpm],\n'
        '  "style_tags": ["epic", "orchestral", "kawaii_future_bass", ...],\n'
        '  "source_work": "anime/game/artist name this song is from",\n'
        '  "key_timestamps": [{"label": "chorus", "sec": 62}, ...],\n'
        '  "confidence_note": "explain what you are sure about and what is uncertain"\n'
        "}"
    )

    return prompt
