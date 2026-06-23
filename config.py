"""
Song Knowledge Agent v2.0 配置

所有配置项通过环境变量读取，支持 .env 文件。
阈值、路径、API 参数统一管理。
"""
import os
from dotenv import load_dotenv

# 加载 .env 文件（若存在）
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))


class Config:
    """全局配置单例"""

    # ============================================================
    # 路径
    # ============================================================
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = os.path.join(BASE_DIR, "data")

    PATHS = {
        "raw": os.path.join(DATA_DIR, "raw"),
        "master": os.path.join(DATA_DIR, "db", "master.xlsx"),
        "history": os.path.join(DATA_DIR, "db", "history"),
        "logs": os.path.join(DATA_DIR, "db", "logs"),
        "match_output": os.path.join(DATA_DIR, "match_output"),
        "db": os.path.join(DATA_DIR, "db", "songs.db"),
    }

    # ============================================================
    # Deepseek API
    # ============================================================
    DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")

    # ============================================================
    # 匹配置信度阈值
    # ============================================================
    CONFIDENCE_AUTO = float(os.environ.get("CONFIDENCE_AUTO", "0.85"))       # ≥ 此值自动通过
    CONFIDENCE_REVIEW = float(os.environ.get("CONFIDENCE_REVIEW", "0.60"))   # ≥ 此值转人工审核；低于则为 unknown

    # ============================================================
    # AI 调用参数
    # ============================================================
    AI_MAX_CANDIDATES = int(os.environ.get("AI_MAX_CANDIDATES", "50"))       # 候选列表截断数
    AI_TEMPERATURE = float(os.environ.get("AI_TEMPERATURE", "0.2"))          # LLM 温度
    AI_MAX_TOKENS = int(os.environ.get("AI_MAX_TOKENS", "200"))              # 单次响应最大 token

    # ============================================================
    # 审计日志保留天数
    # ============================================================
    AUDIT_RETENTION_DAYS = int(os.environ.get("AUDIT_RETENTION_DAYS", "30"))

    @classmethod
    def validate(cls) -> bool:
        """验证必要配置是否存在"""
        if not cls.DEEPSEEK_API_KEY:
            print("❌ 未设置 DEEPSEEK_API_KEY 环境变量。")
            print("   请在项目根目录创建 .env 文件，内容为：")
            print("   DEEPSEEK_API_KEY=your_api_key_here")
            return False
        return True
