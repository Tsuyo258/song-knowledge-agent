"""
Deepseek AI Client — LLM 客户端

从环境变量读取 API key，提供曲名语义匹配能力。
延迟初始化以减少启动开销。
"""
import json
from openai import OpenAI
from config import Config
from src.ai.prompts import build_match_prompt


class DeepseekClient:
    """Deepseek API 客户端（延迟初始化）"""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._client = None
        return cls._instance

    def _ensure_client(self):
        """延迟初始化 OpenAI 客户端"""
        if self._client is None:
            if not Config.DEEPSEEK_API_KEY:
                raise RuntimeError(
                    "DEEPSEEK_API_KEY not set. "
                    "Create a .env file with: DEEPSEEK_API_KEY=your_key"
                )
            self._client = OpenAI(
                api_key=Config.DEEPSEEK_API_KEY,
                base_url=Config.DEEPSEEK_BASE_URL,
            )

    def match_song(
        self,
        query: str,
        candidates: list[str],
        history_context: list[dict] = None,
    ) -> dict:
        """调用 Deepseek 进行曲名语义匹配。

        Args:
            query:            原始输入曲名
            candidates:       候选曲目列表（最多 AI_MAX_CANDIDATES 条）
            history_context:  历史审核记录（可选，用于上下文注入）

        Returns:
            {
                "match": str,        # 匹配的候选曲名，或 "NOT_FOUND"
                "confidence": float, # 置信度 0.0~1.0
                "reason": str,       # 推理理由
            }
        """
        self._ensure_client()

        # 截断候选列表
        candidates = candidates[:Config.AI_MAX_CANDIDATES]

        # 构建 Prompt
        prompt = build_match_prompt(query, candidates, history_context)

        try:
            response = self._client.chat.completions.create(
                model=Config.DEEPSEEK_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a song name matching expert for anime/MAD/dance music. "
                            "You understand Japanese romaji, hiragana, katakana, kanji, "
                            "Chinese translations, and community nicknames for songs. "
                            "Always return strictly valid JSON matching the requested format."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                response_format={"type": "json_object"},
                temperature=Config.AI_TEMPERATURE,
                max_tokens=Config.AI_MAX_TOKENS,
            )

            raw_content = response.choices[0].message.content

            # 解析并验证
            from src.ai.response_parser import parse_match_response, validate_match_response

            result = parse_match_response(raw_content)
            result = validate_match_response(result, candidates)

            return result

        except Exception as e:
            print(f"  [AI] Deepseek API call failed: {e}")
            return {
                "match": "NOT_FOUND",
                "confidence": 0.0,
                "reason": f"API error: {str(e)[:100]}",
            }

    def extract_song_features(self, query: str, context: str = "") -> dict:
        """推断新曲目的结构化特征（用于 New Song Onboarding）。

        Args:
            query:   曲名字符串
            context: 额外上下文（如来源作品名）

        Returns:
            {
                "title_standard": str,
                "aliases": list[str],
                "bpm_range": list[int],
                "style_tags": list[str],
                "source_work": str,
                "key_timestamps": list[dict],
                "confidence_note": str,
            }
        """
        self._ensure_client()

        from src.ai.prompts import build_onboarding_prompt

        prompt = build_onboarding_prompt(query, context)

        try:
            response = self._client.chat.completions.create(
                model=Config.DEEPSEEK_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an anime/MAD/dance music knowledge expert. "
                            "Given a song name, output structured metadata in JSON format. "
                            "Only output confirmed facts — do not fabricate. "
                            "If uncertain, label clearly in confidence_note."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0.3,
                max_tokens=500,
            )

            raw_content = response.choices[0].message.content

            from src.ai.response_parser import parse_onboarding_response
            return parse_onboarding_response(raw_content)

        except Exception as e:
            print(f"  [AI] Onboarding feature extraction failed: {e}")
            return {
                "title_standard": query,
                "aliases": [],
                "bpm_range": [],
                "style_tags": [],
                "source_work": "",
                "key_timestamps": [],
                "confidence_note": f"extraction failed: {e}",
            }


# 全局单例
def get_client() -> DeepseekClient:
    """获取 DeepseekClient 单例。"""
    return DeepseekClient()
