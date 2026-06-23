import os
import json
from openai import OpenAI

# =========================
# 初始化 AI 客户端（延迟加载，从环境变量读取 key）
# =========================
_client = None

def _get_client():
    """延迟初始化 Deepseek 客户端，API key 从环境变量读取"""
    global _client
    if _client is None:
        api_key = os.environ.get("DEEPSEEK_API_KEY")
        if not api_key:
            raise RuntimeError(
                "未设置 DEEPSEEK_API_KEY 环境变量。\n"
                "请在项目根目录创建 .env 文件，内容为：\n"
                "DEEPSEEK_API_KEY=your_api_key_here"
            )
        _client = OpenAI(
            api_key=api_key,
            base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        )
    return _client


# =========================
# AI 匹配函数
# =========================
def ask_ai(query, candidates):
    """
    使用AI从候选列表中匹配最可能的曲名

    参数:
        query: 用户输入曲名
        candidates: 候选曲名列表

    返回:
        dict:
        {
            "match": "标准曲名 or NOT_FOUND",
            "confidence": 0.0 ~ 1.0
        }
    """

    # =========================
    # 1. 候选裁剪（非常关键）
    # =========================
    if not candidates:
        candidates = []

    # 限制数量（防止token爆炸）
    candidates = candidates[:50]

    # 转字符串（防止格式问题）
    candidate_text = ", ".join(map(str, candidates))

    # =========================
    # 2. 构造 Prompt
    # =========================
    prompt = f"""
你是宅舞曲名匹配专家。

任务：
从候选列表中选择最可能匹配用户输入的标准曲名。

规则：
1. 只返回候选列表中的内容
2. 如果没有合适匹配，返回 NOT_FOUND
3. confidence 表示置信度（0~1）
4. 不要解释，只返回 JSON

候选列表:
{candidate_text}

用户输入:
{query}

返回格式:
{{"match": "xxx", "confidence": 0.9}}
"""

    # =========================
    # 3. 调用AI
    # =========================
    try:
        response = _get_client().chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": "你是一个严格的字符串匹配助手"},
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"},
            temperature=0.2  # 降低随机性
        )

        content = response.choices[0].message.content

        # =========================
        # 4. 解析JSON
        # =========================
        result = json.loads(content)

        # 兜底检查
        if "match" not in result:
            result["match"] = "NOT_FOUND"

        if "confidence" not in result:
            result["confidence"] = 0

        return result

    except Exception as e:
        print("⚠️ AI调用失败:", e)

        # 返回兜底结构（避免主流程崩）
        return {
            "match": "NOT_FOUND",
            "confidence": 0
        }