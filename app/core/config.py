
from pydantic import model_validator
from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict
)


_REQUIRED_SETTINGS_FIELDS = (
    "PIPELINE_STORAGE_LOCAL_ROOT",
    "SECRET_KEY",
    "OPENAI_API_KEY",
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
    "GEMINI_API_KEY",
    "DATABASE_URL",
    "DEEPGRAM_API_KEY",
    "REDIS_HOST",
    "REDIS_PORT",
)


class Settings(BaseSettings):

    PROJECT_NAME: str = "AI ERP Backend"

    API_VERSION: str = "1.0.0"

    ALLOWED_ORIGINS: str = (
        "http://localhost:3000"
    )

    STRIPE_SECRET_KEY: str = ""

    STRIPE_WEBHOOK_SECRET: str = ""

    RAZORPAY_KEY_ID: str = ""

    RAZORPAY_KEY_SECRET: str = ""

    RAZORPAY_WEBHOOK_SECRET: str = ""

    PIPELINE_STORAGE_LOCAL_ROOT: str = ""

    SECRET_KEY: str = ""

    OPENAI_API_KEY: str = ""

    MISTRAL_API_KEY: str = ""

    GROQ_API_KEY: str = ""

    GROQ_MODEL: str = "qwen/qwen3.8-27b"

    GEMINI_API_KEY: str = ""

    DATABASE_URL: str = ""

    DEEPGRAM_API_KEY: str = ""

    REDIS_HOST: str = ""

    REDIS_PORT: int = 0

    RAG_SIMILARITY_THRESHOLD: float = 1.5

    RAG_MAX_CONTEXT_CHARS: int = 12000

    RAG_MAX_INGESTION_CHUNKS: int = 5000

    EMBEDDING_WORKER_BATCH_SIZE: int = 10

    PROVIDER_FAILURE_THRESHOLD: int = 3

    PROVIDER_COOLDOWN_SECONDS: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )

    @model_validator(mode="after")
    def _validate_required_env_fields(self) -> "Settings":
        # Enforce required env presence at runtime without breaking static Settings() typing.
        missing = [
            name for name in _REQUIRED_SETTINGS_FIELDS
            if name not in self.model_fields_set
        ]
        if missing:
            raise ValueError(
                f"Missing required environment settings: {', '.join(missing)}"
            )
        return self


settings = Settings()

import os
for _k in ["OPENAI_API_KEY", "GROQ_API_KEY", "GROQ_MODEL", "GEMINI_API_KEY", "MISTRAL_API_KEY", "SECRET_KEY"]:
    _v = getattr(settings, _k, None)
    if _v:
        os.environ[_k] = str(_v).strip("\"' \t\r\n")