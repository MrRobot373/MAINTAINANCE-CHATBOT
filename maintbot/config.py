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


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    return raw in {"1", "true", "yes", "on"} if raw else default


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

    # Storage: the database, uploaded manuals and vehicle images all live here.
    data_dir: Path = ROOT / "data"
    seed_dir: Path = ROOT / "knowledge"
    model_dir: Path = ROOT / "models" / "all-MiniLM-L6-v2"
    max_upload_mb: int = 100

    # Accounts
    secret_key: str = ""  # generated and kept in data_dir when empty
    admin_username: str = ""  # used once, to create the first account
    admin_password: str = ""
    cookie_secure: bool = False

    # Retrieval and limits
    top_k: int = 6
    max_message_chars: int = 2000
    max_history_turns: int = 10
    rate_limit_per_minute: int = 12
    rate_limit_per_day: int = 1000  # across all users: caps model spend
    trusted_proxy_hops: int = 0

    @classmethod
    def from_env(cls) -> "Config":
        def text(name: str, default: str = "") -> str:
            return os.environ.get(name, "").strip() or default

        return cls(
            gemini_api_key=text("GEMINI_API_KEY"),
            gemini_model=text("GEMINI_MODEL", cls.gemini_model),
            web_search=_bool("WEB_SEARCH", cls.web_search),
            llm_base_url=text("LLM_BASE_URL").rstrip("/"),
            llm_api_key=text("LLM_API_KEY"),
            llm_model=text("LLM_MODEL"),
            data_dir=Path(text("DATA_DIR") or cls.data_dir),
            max_upload_mb=_int("MAX_UPLOAD_MB", cls.max_upload_mb),
            secret_key=text("SECRET_KEY"),
            admin_username=text("ADMIN_USERNAME"),
            admin_password=os.environ.get("ADMIN_PASSWORD", ""),
            cookie_secure=_bool("COOKIE_SECURE", cls.cookie_secure),
            rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", cls.rate_limit_per_minute),
            rate_limit_per_day=_int("RATE_LIMIT_PER_DAY", cls.rate_limit_per_day),
            trusted_proxy_hops=_int("TRUSTED_PROXY_HOPS", cls.trusted_proxy_hops),
        )
