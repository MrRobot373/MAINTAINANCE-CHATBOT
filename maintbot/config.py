"""Application settings, read once from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a whole number, got {raw!r}") from None


@dataclass(frozen=True)
class Config:
    # Language model. Gemini is used when GEMINI_API_KEY is set; otherwise any
    # OpenAI-compatible endpoint; otherwise answers come straight from the records.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    web_search: bool = True
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    # Retrieval
    knowledge_dir: Path = ROOT / "knowledge"
    model_dir: Path = ROOT / "models" / "all-MiniLM-L6-v2"
    cache_dir: Path = ROOT / ".cache"
    top_k: int = 4

    # Limits
    max_message_chars: int = 2000
    max_history_turns: int = 10
    rate_limit_per_minute: int = 12
    rate_limit_per_day: int = 1000  # across all visitors: caps model spend
    trusted_proxy_hops: int = 0

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ.get
        return cls(
            gemini_api_key=env("GEMINI_API_KEY", "").strip(),
            gemini_model=env("GEMINI_MODEL", "").strip() or cls.gemini_model,
            web_search=env("WEB_SEARCH", "true").strip().lower() in {"1", "true", "yes", "on"},
            llm_base_url=env("LLM_BASE_URL", "").strip().rstrip("/"),
            llm_api_key=env("LLM_API_KEY", "").strip(),
            llm_model=env("LLM_MODEL", "").strip(),
            knowledge_dir=Path(env("KNOWLEDGE_DIR") or cls.knowledge_dir),
            cache_dir=Path(env("CACHE_DIR") or cls.cache_dir),
            rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", cls.rate_limit_per_minute),
            rate_limit_per_day=_int("RATE_LIMIT_PER_DAY", cls.rate_limit_per_day),
            trusted_proxy_hops=_int("TRUSTED_PROXY_HOPS", cls.trusted_proxy_hops),
        )
