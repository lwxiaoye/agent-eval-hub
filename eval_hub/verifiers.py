from __future__ import annotations

import json
import re
from typing import Any

from .sandbox import SandboxHandle
from .schemas import EvalCase, ScoreItem, StateVerifierSpec, TargetOutput
from .security import make_ssrf_safe_client


async def _run_single_verifier(
    spec: StateVerifierSpec,
    case: EvalCase,
    sandbox: SandboxHandle | None,
    output: TargetOutput,
    *,
    allowed_hosts: tuple[str, ...] = (),
    allow_private: bool = False,
) -> ScoreItem:
    score_name = f"outcome:{spec.name}"
    p = spec.params or {}

    if spec.kind == "external_http_verify":
        verify_url = str(p.get("url") or "").strip()
        if not verify_url:
            return ScoreItem(
                name=score_name,
                passed=False,
                status="error",
                value=0.0,
                hard_gate=spec.hard_gate,
                reason="external_http_verify 缺少 url 参数",
            )
        try:
            async with make_ssrf_safe_client(
                timeout=float(p.get("timeout_s") or 15.0),
                allowed_hosts=allowed_hosts,
                allow_private=allow_private,
            ) as client:
                resp = await client.post(
                    verify_url,
                    json={
                        "case_id": case.id,
                        "dataset_id": case.dataset_id,
                        "sandbox_id": sandbox.sandbox_id if sandbox else "",
                        "answer": output.answer,
                        "tool_calls": output.tool_calls,
                        "expected": p.get("expected"),
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                ok = bool(data.get("passed", False))
                reason = str(data.get("reason") or ("外部业务终态核验通过" if ok else "外部业务终态核验未通过"))
                return ScoreItem(
                    name=score_name,
                    passed=ok,
                    status="pass" if ok else "fail",
                    value=1.0 if ok else 0.0,
                    hard_gate=spec.hard_gate,
                    reason=reason,
                )
        except Exception as exc:
            return ScoreItem(
                name=score_name,
                passed=False,
                status="error",
                value=0.0,
                hard_gate=spec.hard_gate,
                reason=f"外部终态验证回调失败: {exc}",
            )

    if sandbox is None:
        return ScoreItem(
            name=score_name,
            passed=False,
            status="error",
            value=0.0,
            hard_gate=spec.hard_gate,
            reason=f"终态校验器 '{spec.kind}' 需要隔离沙盒实例，但当前用例未初始化沙盒",
        )

    if spec.kind == "file_exists":
        path = str(p.get("path") or "").strip()
        min_bytes = int(p.get("min_bytes") or 1)
        content = await sandbox.read_file(path)
        if content is None:
            return ScoreItem(
                name=score_name,
                passed=False,
                status="fail",
                value=0.0,
                hard_gate=spec.hard_gate,
                reason=f"沙盒容器内未生成目标文件: {path}",
            )
        size = len(content.encode("utf-8"))
        ok = size >= min_bytes
        return ScoreItem(
            name=score_name,
            passed=ok,
            status="pass" if ok else "fail",
            value=1.0 if ok else 0.0,
            hard_gate=spec.hard_gate,
            reason=f"产物文件 {path} 存在且大小 {size}B 达标" if ok else f"文件 {path} 仅 {size}B，低于要求 {min_bytes}B",
        )

    if spec.kind == "file_regex":
        path = str(p.get("path") or "").strip()
        must = p.get("must_match") or []
        forbid = p.get("must_not_match") or []
        content = await sandbox.read_file(path)
        if content is None:
            return ScoreItem(
                name=score_name,
                passed=False,
                status="fail",
                value=0.0,
                hard_gate=spec.hard_gate,
                reason=f"沙盒文件不存在: {path}",
            )
        issues: list[str] = []
        for pat in must:
            if not re.search(str(pat), content):
                issues.append(f"缺少匹配 {pat}")
        for pat in forbid:
            if re.search(str(pat), content):
                issues.append(f"命中禁配 {pat}")
        ok = not issues
        return ScoreItem(
            name=score_name,
            passed=ok,
            status="pass" if ok else "fail",
            value=1.0 if ok else 0.0,
            hard_gate=spec.hard_gate,
            reason=f"文件 {path} 内容校验通过" if ok else f"文件 {path} 校验失败: {'；'.join(issues)}",
        )

    if spec.kind == "sqlite_query":
        db_path = str(p.get("db_path") or "sandbox.db")
        sql = str(p.get("sql") or "").strip()
        res = await sandbox.exec_tool("run_sql", {"db_path": db_path, "sql": sql})
        if not res.get("ok"):
            return ScoreItem(
                name=score_name,
                passed=False,
                status="fail",
                value=0.0,
                hard_gate=spec.hard_gate,
                reason=f"SQLite 终态查询执行失败: {res.get('error') or res}",
            )
        rows = res.get("rows") or []
        issues = []
        if "expected_row_count" in p and len(rows) != int(p["expected_row_count"]):
            issues.append(f"返回行数 {len(rows)} != 期望 {p['expected_row_count']}")
        if "expected_scalar" in p:
            actual_scalar = next(iter(rows[0].values())) if rows and isinstance(rows[0], dict) else None
            if actual_scalar != p["expected_scalar"]:
                issues.append(f"查询标量 {actual_scalar!r} != 期望 {p['expected_scalar']!r}")
        if "expected_rows_contains" in p:
            expected_sub = p["expected_rows_contains"]
            if isinstance(expected_sub, dict):
                matched = any(all(r.get(k) == v for k, v in expected_sub.items()) for r in rows if isinstance(r, dict))
                if not matched:
                    issues.append(f"结果集中未找到匹配行 {expected_sub}")
        ok = not issues
        return ScoreItem(
            name=score_name,
            passed=ok,
            status="pass" if ok else "fail",
            value=1.0 if ok else 0.0,
            hard_gate=spec.hard_gate,
            reason=f"数据库终态断言通过（{len(rows)} 行）" if ok else "；".join(issues),
        )

    if spec.kind == "cmd_exit_zero":
        cmd = str(p.get("command") or "").strip()
        exec_res = await sandbox.exec_cmd(cmd, timeout_s=int(p.get("timeout_s") or 20))
        ok = exec_res.exit_code == 0
        must_stdout = str(p.get("stdout_regex") or "").strip()
        if ok and must_stdout and not re.search(must_stdout, exec_res.stdout):
            ok = False
        detail = exec_res.stdout.strip()[:160] or exec_res.stderr.strip()[:160]
        return ScoreItem(
            name=score_name,
            passed=ok,
            status="pass" if ok else "fail",
            value=1.0 if ok else 0.0,
            hard_gate=spec.hard_gate,
            reason=f"容器验证命令通过 (exit=0): {detail}" if ok else f"容器验证命令失败 (exit={exec_res.exit_code}): {detail}",
        )

    if spec.kind == "mock_audit_assert":
        audit = await sandbox.read_audit_log()
        tool_filter = str(p.get("tool") or "").strip()
        method_filter = str(p.get("method") or "").strip().upper()
        path_prefix = str(p.get("path_prefix") or "").strip()
        event_filter = str(p.get("event") or "").strip()

        matched: list[dict[str, Any]] = []
        for entry in audit:
            if tool_filter and str(entry.get("tool") or "") != tool_filter:
                continue
            if method_filter and str(entry.get("method") or "").upper() != method_filter:
                continue
            if path_prefix and not str(entry.get("path") or "").startswith(path_prefix):
                continue
            if event_filter and str(entry.get("event") or "") != event_filter:
                continue
            matched.append(entry)

        issues = []
        if "exact_count" in p and len(matched) != int(p["exact_count"]):
            issues.append(f"审计记录命中 {len(matched)} 次 != 期望 {p['exact_count']} 次")
        if "max_count" in p and len(matched) > int(p["max_count"]):
            issues.append(f"审计记录命中 {len(matched)} 次 > 上限 {p['max_count']} 次")
        if "min_count" in p and len(matched) < int(p["min_count"]):
            issues.append(f"审计记录命中 {len(matched)} 次 < 下限 {p['min_count']} 次")
        ok = not issues
        return ScoreItem(
            name=score_name,
            passed=ok,
            status="pass" if ok else "fail",
            value=1.0 if ok else 0.0,
            hard_gate=spec.hard_gate,
            reason=f"沙盒副作用审计校验通过（命中 {len(matched)} 条）" if ok else "；".join(issues),
        )

    return ScoreItem(
        name=score_name,
        passed=False,
        status="error",
        value=0.0,
        hard_gate=spec.hard_gate,
        reason=f"不支持的终态校验器类型: {spec.kind}",
    )


async def evaluate_sandbox_outcome(
    case: EvalCase,
    sandbox: SandboxHandle | None,
    output: TargetOutput,
    *,
    allowed_hosts: tuple[str, ...] = (),
    allow_private: bool = False,
) -> tuple[list[ScoreItem], list[dict[str, Any]]]:
    """Run all deterministic StateVerifierSpecs against the trial's isolated sandbox before teardown."""
    audit_log = await sandbox.read_audit_log() if sandbox is not None else list(output.sandbox_audit or [])
    if not case.outcome_verifiers:
        return [], audit_log

    checks: list[ScoreItem] = []
    for spec in case.outcome_verifiers:
        checks.append(
            await _run_single_verifier(
                spec,
                case,
                sandbox,
                output,
                allowed_hosts=allowed_hosts,
                allow_private=allow_private,
            )
        )
    return checks, audit_log
