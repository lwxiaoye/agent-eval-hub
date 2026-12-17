from __future__ import annotations

import os
from dataclasses import dataclass


def _parse_bool(raw: str, default: bool = False) -> bool:
    val = (raw or "").strip().lower()
    if not val:
        return default
    return val in ("1", "true", "yes", "on")


def _parse_csv_tuple(raw: str) -> tuple[str, ...]:
    return tuple(x.strip().lower() for x in (raw or "").split(",") if x.strip())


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
    allow_plaintext_secrets: bool = True
    # SSRF & outbound egress controls
    allowed_egress_hosts: tuple[str, ...] = ()
    allow_private_egress: bool = False
    # Docker container sandbox controls
    docker_host: str = ""
    sandbox_default_image: str = "agent-eval-sandbox:latest"
    sandbox_network: str = "evalhub_sandbox_net"
    sandbox_mem_limit: str = "512m"
    sandbox_cpu_quota: int = 1_000_000_000  # 1 vCPU in nano_cpus
    sandbox_pids_limit: int = 128
    sandbox_timeout_s: int = 60

    @classmethod
    def from_env(cls) -> "Settings":
        raw_cors = os.getenv("EVAL_HUB_CORS_ORIGINS", "*").strip()
        cors_origins = tuple(x.strip() for x in raw_cors.split(",") if x.strip()) or ("*",)
        enc_key = os.getenv("EVAL_HUB_ENCRYPTION_KEY", "").strip()
        # Allow plaintext only when explicitly permitted or when no strict mode is enforced
        strict_secrets = _parse_bool(os.getenv("EVAL_HUB_REQUIRE_ENCRYPTION", ""), default=False)
        allow_plain = _parse_bool(
            os.getenv("EVAL_HUB_ALLOW_PLAINTEXT_SECRETS", ""),
            default=not strict_secrets,
        )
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
            allow_unsafe_plugins=_parse_bool(os.getenv("EVAL_HUB_ALLOW_UNSAFE_PLUGINS", ""), default=False),
            encryption_key=enc_key,
            allow_plaintext_secrets=allow_plain,
            allowed_egress_hosts=_parse_csv_tuple(os.getenv("EVAL_HUB_ALLOWED_HOSTS", "")),
            allow_private_egress=_parse_bool(os.getenv("EVAL_HUB_ALLOW_PRIVATE_EGRESS", ""), default=False),
            docker_host=os.getenv("DOCKER_HOST", "").strip(),
            sandbox_default_image=os.getenv("EVAL_HUB_SANDBOX_IMAGE", "agent-eval-sandbox:latest").strip(),
            sandbox_network=os.getenv("EVAL_HUB_SANDBOX_NETWORK", "evalhub_sandbox_net").strip(),
            sandbox_mem_limit=os.getenv("EVAL_HUB_SANDBOX_MEM", "512m").strip(),
            sandbox_cpu_quota=int(os.getenv("EVAL_HUB_SANDBOX_NANO_CPUS", "1000000000")),
            sandbox_pids_limit=int(os.getenv("EVAL_HUB_SANDBOX_PIDS", "128")),
            sandbox_timeout_s=int(os.getenv("EVAL_HUB_SANDBOX_TIMEOUT_S", "60")),
        )
