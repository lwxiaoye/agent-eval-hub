from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    admin_token: str = ""
    reviewer_token: str = ""
    viewer_token: str = ""
    judge_api_base: str = ""
    judge_api_key: str = ""
    judge_model: str = "gpt-4o-mini"
    host: str = "0.0.0.0"
    port: int = 8090
    cors_origins: tuple[str, ...] = ("*",)
    plugin_dir: str = ""
    allow_unsafe_plugins: bool = False
    encryption_key: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        raw_cors = os.getenv("EVAL_HUB_CORS_ORIGINS", "*").strip()
        cors_origins = tuple(x.strip() for x in raw_cors.split(",") if x.strip()) or ("*",)
        allow_unsafe = os.getenv("EVAL_HUB_ALLOW_UNSAFE_PLUGINS", "").strip().lower() in ("1", "true", "yes")
        return cls(
            database_url=os.getenv(
                "DATABASE_URL",
                "postgresql+psycopg://evalhub:evalhub_secret@localhost:5432/evalhub",
            ),
            admin_token=os.getenv("EVAL_HUB_ADMIN_TOKEN", "").strip(),
            reviewer_token=os.getenv("EVAL_HUB_REVIEWER_TOKEN", "").strip(),
            viewer_token=os.getenv("EVAL_HUB_VIEWER_TOKEN", "").strip(),
            judge_api_base=os.getenv("JUDGE_API_BASE", "").strip(),
            judge_api_key=os.getenv("JUDGE_API_KEY", "").strip(),
            judge_model=os.getenv("JUDGE_MODEL", "gpt-4o-mini").strip(),
            host=os.getenv("EVAL_HUB_HOST", "0.0.0.0").strip(),
            port=int(os.getenv("EVAL_HUB_PORT", "8090")),
            cors_origins=cors_origins,
            plugin_dir=os.getenv("EVAL_HUB_PLUGIN_DIR", "").strip(),
            allow_unsafe_plugins=allow_unsafe,
            encryption_key=os.getenv("EVAL_HUB_ENCRYPTION_KEY", "").strip(),
        )
