"""Environment-backed application settings and retrieval-mode validation.

集中管理数据库、调度器、搜索 API 与合规爬虫的可调参数。
"""

from typing import Any, Dict, List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration loaded from ``SOURCE_INTEL_*`` variables.

    运行时参数优先从环境变量读取，便于密钥与代码分离。
    """

    app_name: str = "Global Source Intelligence API"
    api_prefix: str = "/api/v1"
    database_url: str = "sqlite+aiosqlite:///./source_registry.db"
    retrieval_mode: str = "API_ONLY"
    user_agent: str = "GlobalSourceRegistry/0.1 (+compliant public-source monitor)"
    request_timeout_seconds: float = 10.0
    max_redirects: int = 5
    max_probe_bytes: int = 512_000
    default_check_frequency_minutes: int = 720
    scheduler_enabled: bool = False
    scheduler_interval_seconds: int = 300
    scheduler_batch_size: int = 25
    crawler_request_delay_seconds: float = 2.0
    crawler_max_pages_per_run: int = 20
    crawler_max_content_bytes: int = 2_000_000
    search_provider_configs: List[Dict[str, Any]] = Field(default_factory=list)
    cors_origins: List[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="SOURCE_INTEL_",
        extra="ignore",
    )

    @field_validator("retrieval_mode")
    @classmethod
    def validate_retrieval_mode(cls, value: str) -> str:
        """Normalize the mode and reject configurations outside the safe modes."""

        normalized = value.strip().upper()
        if normalized not in {"API_ONLY", "API_AND_CRAWLER"}:
            raise ValueError("retrieval_mode must be API_ONLY or API_AND_CRAWLER")
        return normalized
