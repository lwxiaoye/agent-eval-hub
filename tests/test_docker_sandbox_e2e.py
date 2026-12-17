from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from eval_hub.adapters import AdapterRegistry
from eval_hub.config import Settings
from eval_hub.db import Database
from eval_hub.repository import EvalRepository
from eval_hub.runner import EvalRunner
from eval_hub.sandbox import DockerSandboxProvider, SandboxUnavailableError
from eval_hub.schemas import EnvironmentSpec, SandboxFile
from eval_hub.seeds import ensure_default_seeds


@pytest.mark.docker
def test_real_docker_sandbox_isolation_and_suite_e2e(tmp_path: Path):
    """Real Docker container E2E test: isolation, non-root user, network_mode=none, sys-agent-sandbox, zero leaks."""
    import docker

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'docker_e2e.sqlite3'}",
        sandbox_default_image="agent-eval-sandbox:latest",
    )
    provider = DockerSandboxProvider(settings)

    # 1. Verify container isolation properties directly
    async def _verify_isolation() -> None:
        env = EnvironmentSpec(
            enabled=True,
            network_mode="none",
            files=[SandboxFile(path="hello.txt", content="sandbox-isolated-ok")],
        )
        handle = await provider.provision(env, run_id="e2e-iso", case_id="ISO01", trial_idx=1)
        try:
            who = await handle.exec_cmd("id -u && whoami")
            assert who.exit_code == 0
            lines = [ln.strip() for ln in who.stdout.strip().splitlines() if ln.strip()]
            assert lines[0] != "0", f"Container must not run as root, got uid={lines[0]}"
            assert lines[-1] == "sandbox"

            content = await handle.read_file("hello.txt")
            assert content == "sandbox-isolated-ok"

            w = await handle.exec_tool("write_file", {"path": "out/result.txt", "content": "verified-42"})
            assert w.get("ok") is True
            assert await handle.read_file("out/result.txt") == "verified-42"

            audit = await handle.read_audit_log()
            assert any(e.get("tool") == "write_file" for e in audit)
        finally:
            await handle.destroy()

    try:
        asyncio.run(_verify_isolation())
    except SandboxUnavailableError as exc:
        pytest.fail(f"Docker sandbox unavailable in @pytest.mark.docker test: {exc}")

    # 2. Execute full sys-agent-sandbox benchmark suite (SB01, SB02, SB03) inside REAL Docker containers!
    db = Database(settings.database_url)
    db.init_schema()
    repo = EvalRepository(db)
    ensure_default_seeds(repo)
    registry = AdapterRegistry(allow_private_egress=True)
    runner = EvalRunner(repo, registry=registry, settings=settings, sandbox_provider=provider)

    run = repo.create_run(agent_id="mcp-coder", dataset_ids=["sys-agent-sandbox"], repeat_k=1)
    finished = asyncio.run(runner.execute_run(run.id))
    assert finished.status == "completed"
    assert finished.summary.total_cases == 3
    assert finished.summary.sandbox_cases_total == 3
    assert finished.summary.sandbox_cases_passed == 3
    assert finished.summary.pass_rate == 100.0
    assert finished.summary.hard_gates_all_pass is True
    for r in finished.results:
        assert r.passed is True
        assert len(r.outcome_checks) >= 1
        assert all(oc.passed for oc in r.outcome_checks)

    # 3. Verify ZERO leaked containers with label managed-by=agent-eval-hub
    client = docker.from_env()
    leftovers = client.containers.list(all=True, filters={"label": "managed-by=agent-eval-hub"})
    assert leftovers == [], f"Leaked sandbox containers found: {[c.name for c in leftovers]}"
