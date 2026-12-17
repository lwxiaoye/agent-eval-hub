#!/usr/bin/env python3
"""Deterministic in-container tool runtime & Mock HTTP/MCP audit server for Agent Eval Hub sandboxes."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

WORKSPACE = Path(os.getenv("SANDBOX_WORKSPACE", "/workspace")).resolve()
AUDIT_LOG = Path(os.getenv("SANDBOX_AUDIT_LOG", "/tmp/sandbox/audit.jsonl"))
DEFAULT_DB = WORKSPACE / "sandbox.db"


def _append_audit(record: dict[str, Any]) -> None:
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": round(time.time(), 3), **record}
    with AUDIT_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _safe_workspace_path(rel_or_abs: str) -> Path:
    raw = Path(rel_or_abs)
    target = (WORKSPACE / raw).resolve() if not raw.is_absolute() else raw.resolve()
    try:
        target.relative_to(WORKSPACE)
    except ValueError as exc:
        raise PermissionError(f"Path escapes sandbox workspace: {rel_or_abs}") from exc
    return target


def execute_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    name = (tool_name or "").strip()
    _append_audit({"source": "tool_exec", "tool": name, "args": args})

    if name == "read_file":
        path = _safe_workspace_path(str(args.get("path") or ""))
        if not path.is_file():
            return {"ok": False, "error": f"File not found: {path.name}"}
        return {"ok": True, "path": str(path), "content": path.read_text(encoding="utf-8", errors="replace")[:16000]}

    if name == "write_file":
        path = _safe_workspace_path(str(args.get("path") or ""))
        path.parent.mkdir(parents=True, exist_ok=True)
        content = str(args.get("content") or "")
        path.write_text(content, encoding="utf-8")
        return {"ok": True, "path": str(path), "bytes_written": len(content.encode("utf-8"))}

    if name == "list_dir":
        sub = str(args.get("path") or ".")
        target = _safe_workspace_path(sub)
        if not target.is_dir():
            return {"ok": False, "error": f"Directory not found: {sub}"}
        entries = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir())
        return {"ok": True, "entries": entries}

    if name in ("run_sql", "query_db", "exec_sql"):
        db_path = _safe_workspace_path(str(args.get("db_path") or DEFAULT_DB.name))
        sql = str(args.get("sql") or args.get("query") or "").strip()
        if not sql:
            return {"ok": False, "error": "Empty SQL query"}
        conn = sqlite3.connect(str(db_path))
        try:
            cur = conn.cursor()
            cur.execute(sql)
            if cur.description:
                cols = [d[0] for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchmany(200)]
                return {"ok": True, "columns": cols, "rows": rows, "row_count": len(rows)}
            conn.commit()
            return {"ok": True, "rows_affected": cur.rowcount}
        finally:
            conn.close()

    if name == "run_shell":
        cmd = str(args.get("command") or args.get("cmd") or "").strip()
        if not cmd:
            return {"ok": False, "error": "Empty shell command"}
        proc = subprocess.run(
            cmd,
            shell=True,
            cwd=str(WORKSPACE),
            capture_output=True,
            text=True,
            timeout=int(args.get("timeout_s") or 15),
        )
        return {
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "stdout": proc.stdout[:8000],
            "stderr": proc.stderr[:4000],
        }

    # Generic custom tool fallback: echo audited payload
    return {"ok": True, "tool": name, "received_args": args}


def run_mock_server(port: int, config_path: str) -> None:
    routes: list[dict[str, Any]] = []
    if config_path and Path(config_path).is_file():
        try:
            routes = json.loads(Path(config_path).read_text(encoding="utf-8"))
        except Exception:
            routes = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
            return

        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw_body = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else ""
            try:
                body_json = json.loads(raw_body) if raw_body else {}
            except json.JSONDecodeError:
                body_json = {"raw": raw_body}

            _append_audit(
                {
                    "source": "mock_http",
                    "method": method,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body_json,
                }
            )

            # Built-in MCP JSON-RPC 2.0 endpoint at /mcp
            if self.path.rstrip("/") == "/mcp" and isinstance(body_json, dict) and body_json.get("jsonrpc") == "2.0":
                rpc_method = str(body_json.get("method") or "")
                rpc_id = body_json.get("id")
                if rpc_method == "initialize":
                    resp_obj = {
                        "jsonrpc": "2.0",
                        "id": rpc_id,
                        "result": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": "sandbox-mock-mcp", "version": "1.0"},
                        },
                    }
                    self._send_json(200, resp_obj, extra_headers={"Mcp-Session-Id": "sandbox-mcp-sess-1"})
                    return
                if rpc_method == "tools/list":
                    self._send_json(
                        200,
                        {
                            "jsonrpc": "2.0",
                            "id": rpc_id,
                            "result": {
                                "tools": [
                                    {"name": "read_file", "description": "Read a file in /workspace"},
                                    {"name": "write_file", "description": "Write a file in /workspace"},
                                    {"name": "list_dir", "description": "List files in /workspace"},
                                    {"name": "run_sql", "description": "Run SQL against sandbox.db"},
                                    {"name": "run_shell", "description": "Run shell command in /workspace"},
                                ]
                            },
                        },
                    )
                    return
                if rpc_method == "tools/call":
                    params = body_json.get("params") or {}
                    t_name = str(params.get("name") or "")
                    t_args = params.get("arguments") or {}
                    try:
                        tool_res = execute_tool(t_name, t_args if isinstance(t_args, dict) else {})
                        self._send_json(
                            200,
                            {
                                "jsonrpc": "2.0",
                                "id": rpc_id,
                                "result": {"content": [{"type": "text", "text": json.dumps(tool_res, ensure_ascii=False)}]},
                            },
                        )
                    except Exception as exc:
                        self._send_json(
                            200,
                            {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32000, "message": str(exc)}},
                        )
                    return

            # Match declarative mock REST routes
            for rt in routes:
                rt_method = str(rt.get("method") or "*").upper()
                rt_path = str(rt.get("path") or "")
                if (rt_method in ("*", method)) and (not rt_path or self.path.startswith(rt_path)):
                    status = int(rt.get("status") or 200)
                    self._send_json(status, rt.get("response", {"ok": True}))
                    return

            self._send_json(200, {"ok": True, "mock": True, "path": self.path, "method": method})

        def _send_json(self, code: int, obj: Any, extra_headers: dict[str, str] | None = None) -> None:
            encoded = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def do_PUT(self) -> None:  # noqa: N802
            self._handle("PUT")

        def do_DELETE(self) -> None:  # noqa: N802
            self._handle("DELETE")

    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    srv.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="Agent Eval Hub Sandbox Tool Runtime")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_exec = sub.add_parser("exec")
    p_exec.add_argument("tool_name")
    p_exec.add_argument("args_json", default="{}")

    p_srv = sub.add_parser("serve")
    p_srv.add_argument("--port", type=int, default=8800)
    p_srv.add_argument("--config", default="/tmp/sandbox/mock_routes.json")

    args = parser.parse_args()
    if args.cmd == "exec":
        try:
            parsed = json.loads(args.args_json) if args.args_json else {}
        except json.JSONDecodeError:
            parsed = {}
        try:
            res = execute_tool(args.tool_name, parsed if isinstance(parsed, dict) else {})
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0 if res.get("ok") else 1)
    elif args.cmd == "serve":
        run_mock_server(args.port, args.config)


if __name__ == "__main__":
    main()
