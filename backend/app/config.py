"""Application settings, loaded from environment variables (prefix-free) and an optional .env file."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    app_name: str = "JobPilot"

    # --- Database ---
    database_url: str = "postgresql+asyncpg://jobpilot:jobpilot@localhost:5432/jobpilot"

    # --- Security ---
    # 32 random bytes, urlsafe-base64. Generate with: python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
    jobpilot_master_key: SecretStr = SecretStr("")
    jwt_secret: SecretStr = SecretStr("")
    access_token_ttl_min: int = 30
    refresh_token_ttl_days: int = 14
    cookie_secure: bool = True
    cookie_domain: str | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    # Only trust X-Forwarded-For when running behind our own reverse proxy.
    trust_proxy_headers: bool = False
    allow_registration: bool = True

    # --- Rate limiting (per process; requests per minute) ---
    rate_limit_auth_per_min: int = 10
    rate_limit_default_per_min: int = 240

    # --- Storage ---
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_root: str = "./data/storage"
    s3_endpoint_url: str | None = None
    s3_public_endpoint_url: str | None = None  # hostname browsers use for presigned URLs
    s3_bucket: str = "jobpilot"
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None
    max_upload_mb: int = 10

    # --- Platform sign-in ---
    # "Connect" opens a real Chromium window on the machine running the API, where the user signs in.
    # Only useful when that machine is the user's own computer; servers turn it off and users paste
    # a session file instead.
    login_window_enabled: bool = True

    # --- Web search (career sites) ---
    # Companies' job boards are found partly by an LLM searching the web with its built-in search
    # tool: OpenAI's, when OPENAI_API_KEY is set. Without it that part is skipped.
    openai_api_key: SecretStr | None = None
    web_search_model: str = "gpt-5.5"
    web_search_max_searches: int = 3  # search tool calls per request
    web_search_usd_per_1k: float = 10.0  # per search call, on top of tokens

    # --- LLM ---
    llm_provider: Literal["anthropic", "fake"] = "anthropic"
    anthropic_api_key: SecretStr | None = None
    llm_model_default: str = "claude-opus-5-5"
    # Per-purpose overrides, e.g. LLM_MODELS='{"jd_extract": "claude-haiku-4-5"}'
    llm_models: dict[str, str] = Field(default_factory=dict)
    # Per-purpose effort overrides (Opus 5.5 defaults to "medium"; thinking is always on).
    llm_efforts: dict[str, str] = Field(
        default_factory=lambda: {"parse_resume": "low", "jd_extract": "low", "judge": "low"}
    )
    # Server-side refusal fallback ("fallbacks": "default"). Claude API only; disable for Bedrock/Vertex.
    llm_refusal_fallback: bool = True
    llm_default_monthly_budget_usd: float = 25.0
    # How uploaded resumes are read: "ai" (Claude), "offline" (rule-based, free, no network), or
    # "auto" = AI when an Anthropic key is configured, otherwise offline.
    resume_reader: Literal["auto", "ai", "offline"] = "auto"
    # How tailored resumes are made: "ai" (Claude rewords and reorders, then every claim is checked),
    # "offline" (your own bullets, reordered for the job; free), or "auto" as above.
    resume_tailor: Literal["auto", "ai", "offline"] = "auto"
    llm_prices: dict[str, dict[str, float]] = Field(default_factory=dict)

    # --- Logging ---
    log_level: str = "INFO"
    log_json: bool = True

    def model_for(self, purpose: str) -> str:
        return self.llm_models.get(purpose, self.llm_model_default)

    def effort_for(self, purpose: str) -> str | None:
        return self.llm_efforts.get(purpose)

    def _ai_available(self) -> bool:
        has_key = self.anthropic_api_key is not None and bool(self.anthropic_api_key.get_secret_value())
        return self.llm_provider == "anthropic" and has_key

    def effective_resume_reader(self) -> Literal["ai", "offline"]:
        if self.resume_reader != "auto":
            return self.resume_reader
        return "ai" if self._ai_available() else "offline"

    def effective_resume_tailor(self) -> Literal["ai", "offline"]:
        if self.resume_tailor != "auto":
            return self.resume_tailor
        return "ai" if self._ai_available() else "offline"


@lru_cache
def get_settings() -> Settings:
    return Settings()
