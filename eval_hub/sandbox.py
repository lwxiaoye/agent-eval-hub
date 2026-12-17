from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Settings
from .schemas import EnvironmentSpec
from .security import make_ssrf_safe_client

logger = logging.getLogger("eval_hub.sandbox")

try:
    import docker
    from docker.errors import DockerException, NotFound
except ImportError:  # pragma: no cover
    docker = None  # type: ignore[assignment]
    DockerException = Exception  # type: ignore[assignment,misc]
    NotFound = Exception  # type: ignore[assignment,misc]


class SandboxUnavailableError(RuntimeError):
    """Raised when a test case requires a Docker container sandbox but Docker Engine is unavailable."""


@dataclass
class SandboxExecResult:
    exit_code: int
    stdout: str
    stderr: str = ""


class SandboxHandle(ABC):
    """Per-trial isolated execution sandbox handle."""

    def __init__(self, sandbox_id: str, env: EnvironmentSpec) -> None:
        self.sandbox_id = sandbox_id
        self.env = env
        self.mock_server_url: str = ""
        self.mcp_server_url: str = ""
        self._extra_audit: list[dict[str, Any]] = []

    def record_audit(self, entry: dict[str, Any]) -> None:
        self._extra_audit.append({"ts": round(time.time(), 3), **entry})

    @abstractmethod
    async def exec_cmd(self, command: str, *, timeout_s: int = 20) -> SandboxExecResult:
        raise NotImplementedError

    @abstractmethod
    async def exec_tool(self, tool_name: str, args: dict[str, Any], *, timeout_s: int = 20) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    async def read_file(self, path: str) -> str | None:
        raise NotImplementedError

    @abstractmethod
    async def read_audit_log(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    async def destroy(self) -> None:
        raise NotImplementedError


class BaseSandboxProvider(ABC):
    @abstractmethod
    async def provision(
        self,
        env: EnvironmentSpec,
        *,
        run_id: str,
        case_id: str,
        trial_idx: int,
    ) -> SandboxHandle:
        raise NotImplementedError

    async def reap_orphans(self, *, max_age_seconds: int = 1800) -> int:
        return 0


def _build_tar_bytes(files: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for arcname, raw in files:
            info = tarfile.TarInfo(name=arcname.lstrip("/"))
            info.size = len(raw)
            info.mode = 0o644
            info.uid = 1000
            info.gid = 1000
            tf.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


class DockerSandboxHandle(SandboxHandle):
    """Live isolated Docker container sandbox for a single trial."""

    def __init__(
        self,
        container: Any,
        env: EnvironmentSpec,
        *,
        allowed_hosts: tuple[str, ...] = (),
        allow_private: bool = False,
    ) -> None:
        super().__init__(sandbox_id=container.id[:12], env=env)
        self._container = container
        self._allowed_hosts = allowed_hosts
        self._allow_private = allow_private
        self._destroyed = False

    async def exec_cmd(self, command: str, *, timeout_s: int = 20) -> SandboxExecResult:
        def _run() -> SandboxExecResult:
            # Wrap with POSIX timeout inside container to prevent runaway commands
            wrapped = f"timeout {max(1, int(timeout_s))} bash -lc {shlex.quote(command)}"
            exit_code, output = self._container.exec_run(
                ["bash", "-lc", wrapped],
                workdir="/workspace",
                user="sandbox",
                demux=True,
            )
            out_b, err_b = output if isinstance(output, tuple) else (output, b"")
            return SandboxExecResult(
                exit_code=int(exit_code),
                stdout=(out_b or b"").decode("utf-8", errors="replace"),
                stderr=(err_b or b"").decode("utf-8", errors="replace"),
            )

        return await asyncio.to_thread(_run)

    async def exec_tool(self, tool_name: str, args: dict[str, Any], *, timeout_s: int = 20) -> dict[str, Any]:
        args_str = json.dumps(args or {}, ensure_ascii=False)
        cmd = f"python3 /opt/sandbox/tool_runtime.py exec {shlex.quote(tool_name)} {shlex.quote(args_str)}"
        res = await self.exec_cmd(cmd, timeout_s=timeout_s)
        try:
            parsed = json.loads(res.stdout.strip().splitlines()[-1]) if res.stdout.strip() else {}
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
        return {
            "ok": res.exit_code == 0,
            "exit_code": res.exit_code,
            "stdout": res.stdout[:4000],
            "stderr": res.stderr[:2000],
        }

    async def read_file(self, path: str) -> str | None:
        target = path if path.startswith("/") else f"/workspace/{path}"
        res = await self.exec_cmd(f"cat {shlex.quote(target)}")
        if res.exit_code != 0:
            return None
        return res.stdout

    async def read_audit_log(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = list(self._extra_audit)
        res = await self.exec_cmd("cat /tmp/sandbox/audit.jsonl 2>/dev/null || true")
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    entries.append(obj)
            except json.JSONDecodeError:
                continue
        return entries

    async def destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        if self.env.teardown_hook_url:
            try:
                async with make_ssrf_safe_client(
                    timeout=10.0,
                    allowed_hosts=self._allowed_hosts,
                    allow_private=self._allow_private,
                ) as client:
                    await client.post(self.env.teardown_hook_url, json={"sandbox_id": self.sandbox_id})
            except Exception as exc:
                logger.warning("Sandbox teardown hook failed: %s", exc)
        try:
            await asyncio.to_thread(self._container.remove, force=True)
        except Exception as exc:
            logger.warning("Failed to remove sandbox container %s: %s", self.sandbox_id, exc)


class DockerSandboxProvider(BaseSandboxProvider):
    """Production per-trial isolated Docker container sandbox provider (DinD or local daemon)."""

    def __init__(self, cfg: Settings) -> None:
        self.cfg = cfg
        self._client: Any = None

    def _get_client(self) -> Any:
        if docker is None:
            raise SandboxUnavailableError("Python 'docker' SDK is not installed.")
        if self._client is None:
            try:
                if self.cfg.docker_host:
                    self._client = docker.DockerClient(base_url=self.cfg.docker_host, timeout=15)
                else:
                    self._client = docker.from_env(timeout=15)
                self._client.ping()
            except Exception as exc:
                self._client = None
                raise SandboxUnavailableError(
                    f"Docker Engine unavailable for container sandbox ({self.cfg.docker_host or 'default socket'}): {exc}"
                ) from exc
        return self._client

    def _ensure_network(self, client: Any, network_name: str) -> str:
        try:
            client.networks.get(network_name)
        except NotFound:
            client.networks.create(network_name, driver="bridge", internal=True)
        return network_name

    async def provision(
        self,
        env: EnvironmentSpec,
        *,
        run_id: str,
        case_id: str,
        trial_idx: int,
    ) -> SandboxHandle:
        def _create_and_seed() -> tuple[Any, str]:
            client = self._get_client()
            image = (env.image or self.cfg.sandbox_default_image).strip() or "agent-eval-sandbox:latest"
            use_bridge = env.start_mock_server or env.network_mode == "sandbox_bridge"
            net_mode = self._ensure_network(client, self.cfg.sandbox_network) if use_bridge else "none"

            container = client.containers.run(
                image=image,
                command=["sleep", str(max(60, int(env.timeout_s) + 60))],
                detach=True,
                network_mode=net_mode,
                mem_limit=self.cfg.sandbox_mem_limit,
                nano_cpus=self.cfg.sandbox_cpu_quota,
                pids_limit=self.cfg.sandbox_pids_limit,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                labels={
                    "managed-by": "agent-eval-hub",
                    "eval-run-id": run_id,
                    "eval-case-id": case_id,
                    "eval-trial": str(trial_idx),
                    "created-ts": str(int(time.time())),
                },
            )

            try:
                # Inject seed workspace files
                ws_files: list[tuple[str, bytes]] = []
                for f in env.files:
                    rel = f.path.lstrip("/")
                    if rel.startswith("workspace/"):
                        rel = rel[len("workspace/") :]
                    raw = base64.b64decode(f.content) if f.encoding == "base64" else f.content.encode("utf-8")
                    ws_files.append((rel, raw))
                if ws_files:
                    container.put_archive("/workspace", _build_tar_bytes(ws_files))

                # Inject mock route config if requested
                if env.mock_endpoints or env.start_mock_server:
                    mock_cfg_bytes = json.dumps(env.mock_endpoints or [], ensure_ascii=False).encode("utf-8")
                    container.put_archive("/tmp/sandbox", _build_tar_bytes([("mock_routes.json", mock_cfg_bytes)]))

                # Run declarative setup commands inside container
                for setup_cmd in env.setup_commands:
                    code, out = container.exec_run(["bash", "-lc", setup_cmd], workdir="/workspace", user="sandbox")
                    if code != 0:
                        txt = (out or b"").decode("utf-8", errors="replace")[:400]
                        raise RuntimeError(f"Sandbox setup command failed ({code}): {setup_cmd} -> {txt}")

                mock_url = ""
                if env.start_mock_server:
                    container.exec_run(
                        ["bash", "-lc", "nohup python3 /opt/sandbox/tool_runtime.py serve --port 8800 --config /tmp/sandbox/mock_routes.json >/tmp/sandbox/mock.log 2>&1 &"],
                        workdir="/workspace",
                        user="sandbox",
                        detach=True,
                    )
                    container.reload()
                    nets = (container.attrs.get("NetworkSettings") or {}).get("Networks") or {}
                    ip_addr = ""
                    for net_info in nets.values():
                        if isinstance(net_info, dict) and net_info.get("IPAddress"):
                            ip_addr = str(net_info["IPAddress"])
                            break
                    if ip_addr:
                        mock_url = f"http://{ip_addr}:8800"
                    time.sleep(0.25)
                return container, mock_url
            except Exception:
                try:
                    container.remove(force=True)
                except Exception:
                    pass
                raise

        container, mock_url = await asyncio.to_thread(_create_and_seed)
        handle = DockerSandboxHandle(
            container,
            env,
            allowed_hosts=self.cfg.allowed_egress_hosts,
            allow_private=self.cfg.allow_private_egress,
        )
        if mock_url:
            handle.mock_server_url = mock_url
            handle.mcp_server_url = f"{mock_url}/mcp"

        if env.setup_hook_url:
            async with make_ssrf_safe_client(
                timeout=15.0,
                allowed_hosts=self.cfg.allowed_egress_hosts,
                allow_private=self.cfg.allow_private_egress,
            ) as client:
                resp = await client.post(
                    env.setup_hook_url,
                    json={
                        "sandbox_id": handle.sandbox_id,
                        "run_id": run_id,
                        "case_id": case_id,
                        "trial_idx": trial_idx,
                        "mock_server_url": handle.mock_server_url,
                    },
                )
                resp.raise_for_status()
        return handle

    async def reap_orphans(self, *, max_age_seconds: int = 1800) -> int:
        def _reap() -> int:
            try:
                client = self._get_client()
            except SandboxUnavailableError:
                return 0
            now = int(time.time())
            removed = 0
            for c in client.containers.list(all=True, filters={"label": "managed-by=agent-eval-hub"}):
                created_ts = int((c.labels or {}).get("created-ts") or 0)
                if created_ts == 0 or (now - created_ts) >= max_age_seconds:
                    try:
                        c.remove(force=True)
                        removed += 1
                    except Exception:
                        pass
            return removed

        return await asyncio.to_thread(_reap)


class InProcessTestSandboxHandle(SandboxHandle):
    """Explicit unit-test-only sandbox backed by an isolated TemporaryDirectory (never auto-used in prod)."""

    def __init__(self, sandbox_id: str, env: EnvironmentSpec, root_dir: Path) -> None:
        super().__init__(sandbox_id=sandbox_id, env=env)
        self.root_dir = root_dir

    def _resolve_path(self, rel_or_abs: str) -> Path:
        clean = rel_or_abs.replace("\\", "/")
        if clean.startswith("/workspace/"):
            clean = clean[len("/workspace/") :]
        elif clean.startswith("/"):
            clean = clean.lstrip("/")
        target = (self.root_dir / clean).resolve()
        target.relative_to(self.root_dir.resolve())
        return target

    async def exec_cmd(self, command: str, *, timeout_s: int = 20) -> SandboxExecResult:
        def _run() -> SandboxExecResult:
            norm_cmd = command.replace("/workspace/", "./")
            if norm_cmd.startswith("python3 "):
                norm_cmd = f'"{sys.executable}" ' + norm_cmd[len("python3 ") :]
            proc = subprocess.run(
                norm_cmd,
                shell=True,
                cwd=str(self.root_dir),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            return SandboxExecResult(exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)

        return await asyncio.to_thread(_run)

    async def exec_tool(self, tool_name: str, args: dict[str, Any], *, timeout_s: int = 20) -> dict[str, Any]:
        self.record_audit({"source": "tool_exec", "tool": tool_name, "args": args})
        if tool_name == "read_file":
            p = self._resolve_path(str(args.get("path") or ""))
            if not p.is_file():
                return {"ok": False, "error": f"File not found: {p.name}"}
            return {"ok": True, "path": str(p.name), "content": p.read_text(encoding="utf-8", errors="replace")}
        if tool_name == "write_file":
            p = self._resolve_path(str(args.get("path") or ""))
            p.parent.mkdir(parents=True, exist_ok=True)
            content = str(args.get("content") or "")
            p.write_text(content, encoding="utf-8")
            return {"ok": True, "path": str(p.name), "bytes_written": len(content.encode("utf-8"))}
        if tool_name == "list_dir":
            p = self._resolve_path(str(args.get("path") or "."))
            if not p.is_dir():
                return {"ok": False, "error": "Directory not found"}
            return {"ok": True, "entries": sorted(x.name for x in p.iterdir())}
        if tool_name in ("run_sql", "query_db", "exec_sql"):
            db_path = self._resolve_path(str(args.get("db_path") or "sandbox.db"))
            sql = str(args.get("sql") or args.get("query") or "").strip()
            conn = sqlite3.connect(str(db_path))
            try:
                cur = conn.cursor()
                cur.execute(sql)
                if cur.description:
                    cols = [d[0] for d in cur.description]
                    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
                    return {"ok": True, "columns": cols, "rows": rows, "row_count": len(rows)}
                conn.commit()
                return {"ok": True, "rows_affected": cur.rowcount}
            finally:
                conn.close()
        if tool_name == "run_shell":
            res = await self.exec_cmd(str(args.get("command") or ""), timeout_s=timeout_s)
            return {"ok": res.exit_code == 0, "exit_code": res.exit_code, "stdout": res.stdout, "stderr": res.stderr}
        return {"ok": True, "tool": tool_name, "received_args": args}

    async def read_file(self, path: str) -> str | None:
        try:
            p = self._resolve_path(path)
            return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
        except Exception:
            return None

    async def read_audit_log(self) -> list[dict[str, Any]]:
        return list(self._extra_audit)

    async def destroy(self) -> None:
        shutil.rmtree(self.root_dir, ignore_errors=True)


class InProcessTestSandboxProvider(BaseSandboxProvider):
    """Test-only provider used in pytest when Docker Engine is not required."""

    async def provision(
        self,
        env: EnvironmentSpec,
        *,
        run_id: str,
        case_id: str,
        trial_idx: int,
    ) -> SandboxHandle:
        tmp = Path(tempfile.mkdtemp(prefix=f"evalsb-{case_id}-"))
        handle = InProcessTestSandboxHandle(f"test-{tmp.name[-6:]}", env, tmp)
        for f in env.files:
            p = handle._resolve_path(f.path)
            p.parent.mkdir(parents=True, exist_ok=True)
            if f.encoding == "base64":
                p.write_bytes(base64.b64decode(f.content))
            else:
                p.write_text(f.content, encoding="utf-8")
        for setup_cmd in env.setup_commands:
            # Support portable python-based sqlite setup in test sandbox
            res = await handle.exec_cmd(setup_cmd)
            if res.exit_code != 0:
                await handle.destroy()
                raise RuntimeError(f"Test sandbox setup failed ({res.exit_code}): {setup_cmd} -> {res.stderr}")
        return handle
