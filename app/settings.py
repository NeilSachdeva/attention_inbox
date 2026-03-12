from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _load_dotenv_if_present() -> None:
    env_path = Path(".env")
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass
class Settings:
    app_secret_key: str
    app_password: str
    admin_email: str
    token_enc_key: str
    base_url: str

    google_client_id: str
    google_client_secret: str

    llm_provider: str
    llm_api_key: str
    llm_model: str

    sync_interval_seconds: int
    unread_window_days: int
    database_url: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_dotenv_if_present()
    return Settings(
        app_secret_key=os.getenv("APP_SECRET_KEY", "dev-secret"),
        app_password=os.getenv("APP_PASSWORD", "changeme"),
        admin_email=os.getenv("ADMIN_EMAIL", "owner@example.com"),
        token_enc_key=os.getenv("TOKEN_ENC_KEY", ""),
        base_url=os.getenv("BASE_URL", "http://localhost:8000"),
        google_client_id=os.getenv("GOOGLE_CLIENT_ID", ""),
        google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", ""),
        llm_provider=os.getenv("LLM_PROVIDER", "mock"),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        sync_interval_seconds=int(os.getenv("SYNC_INTERVAL_SECONDS", "180")),
        unread_window_days=int(os.getenv("UNREAD_WINDOW_DAYS", "14")),
        database_url=os.getenv("DATABASE_URL", "sqlite:///./attention_inbox.db"),
    )
