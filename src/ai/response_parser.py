"""
Response Parser — LLM 响应解析与验证

处理 Deepseek API 返回的 JSON 响应，提供：
1. JSON 解析（含 regex 兜底）
2. 字段校验与默认值填充
3. 候选列表约束验证（match 必须在 candidates 中）
"""
import json
import re


def parse_match_response(raw: str) -> dict:
    """解析匹配响应 JSON。

    先尝试 json.loads，失败则用 regex 提取关键字段。

    Args:
        raw: LLM 原始响应字符串

    Returns:
        {"match": str, "confidence": float, "reason": str}
    """
    # 尝试标准 JSON 解析
    try:
        result = json.loads(raw.strip())
        return {
            "match": result.get("match", "NOT_FOUND"),
            "confidence": float(result.get("confidence", 0.0)),
            "reason": result.get("reason", ""),
        }
    except (json.JSONDecodeError, ValueError):
        pass

    # Regex 兜底：提取 match 字段
    match = "NOT_FOUND"
    m = re.search(r'"match"\s*:\s*"([^"]*)"', raw)
    if m:
        match = m.group(1)

    # Regex 兜底：提取 confidence 字段
    confidence = 0.0
    m = re.search(r'"confidence"\s*:\s*([\d.]+)', raw)
    if m:
        try:
            confidence = float(m.group(1))
        except ValueError:
            confidence = 0.0

    # Regex 兜底：提取 reason 字段
    reason = ""
    m = re.search(r'"reason"\s*:\s*"([^"]*)"', raw)
    if m:
        reason = m.group(1)

    return {"match": match, "confidence": confidence, "reason": reason}


def validate_match_response(result: dict, candidates: list[str]) -> dict:
    """验证并修正匹配响应。

    规则：
    1. confidence 钳位到 [0, 1]
    2. match 必须是候选列表中的值或 "NOT_FOUND"
    3. 如果 match 不在候选中但模糊匹配度高，修正为 NOT_FOUND
    4. 确保 reason 字段存在

    Args:
        result:     parse_match_response 的输出
        candidates: 合法候选列表

    Returns:
        验证后的 result
    """
    # 钳位置信度
    confidence = max(0.0, min(1.0, result.get("confidence", 0.0)))
    result["confidence"] = round(confidence, 2)

    # 确保 reason 存在
    if "reason" not in result or not result["reason"]:
        result["reason"] = ""

    # 验证 match 是否在候选列表中
    match = result.get("match", "NOT_FOUND")
    if match == "NOT_FOUND":
        return result

    # 精确匹配
    if match in candidates:
        return result

    # 大小写不敏感匹配
    candidates_lower = {c.lower(): c for c in candidates}
    if match.lower() in candidates_lower:
        result["match"] = candidates_lower[match.lower()]
        return result

    # 不在候选列表中 → 降级为 NOT_FOUND
    # （AI 有时会返回候选列表外的值，这是不允许的）
    result["match"] = "NOT_FOUND"
    result["confidence"] = 0.0
    result["reason"] = (result.get("reason", "") +
                        f" [auto-corrected: '{match}' not in candidates]").strip()

    return result


def parse_onboarding_response(raw: str) -> dict:
    """解析新曲特征推断响应。

    Args:
        raw: LLM 原始响应字符串

    Returns:
        结构化元数据 dict
    """
    defaults = {
        "title_standard": "",
        "aliases": [],
        "bpm_range": [],
        "style_tags": [],
        "source_work": "",
        "key_timestamps": [],
        "confidence_note": "",
    }

    try:
        result = json.loads(raw.strip())
        # 合并默认值
        for key, default in defaults.items():
            if key not in result:
                result[key] = default
        return result
    except (json.JSONDecodeError, ValueError):
        defaults["confidence_note"] = f"JSON parse failed on: {raw[:100]}"
        return defaults
