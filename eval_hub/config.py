from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    admin_token: str = ""
    judge_api_base: str = ""
    judge_api_key: str = ""
    judge_model: str = "gpt-4o-mini"
    host: str = "0.0.0.0"
    port: int = 8090

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv(
                "DATABASE_URL",
                "postgresql+psycopg://evalhub:evalhub_secret@localhost:5432/evalhub",
            ),
            admin_token=os.getenv("EVAL_HUB_ADMIN_TOKEN", "").strip(),
            judge_api_base=os.getenv("JUDGE_API_BASE", "").strip(),
            judge_api_key=os.getenv("JUDGE_API_KEY", "").strip(),
            judge_model=os.getenv("JUDGE_MODEL", "gpt-4o-mini").strip(),
            host=os.getenv("EVAL_HUB_HOST", "0.0.0.0").strip(),
            port=int(os.getenv("EVAL_HUB_PORT", "8090")),
        )
