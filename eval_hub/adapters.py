from __future__ import annotations

import asyncio
import importlib.util
import json
import random
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .schemas import AgentTarget, EvalCase, SpanRecord, TargetOutput

_LOGIN_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_RATE_LIMITERS: dict[str, "AsyncRateLimiter"] = {}
_RETRYABLE_STATUS = {429, 502, 503, 504}


class AsyncRateLimiter:
    """Per-agent lightweight token-bucket QPS limiter."""

    def __init__(self, qps: float) -> None:
        self.interval = 1.0 / max(0.1, float(qps))
        self._lock = asyncio.Lock()
        self._next_allowed = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if now < self._next_allowed:
                await asyncio.sleep(self._next_allowed - now)
                now = time.monotonic()
            self._next_allowed = now + self.interval


async def _acquire_rate_limit(target: AgentTarget) -> None:
    qps = (target.config or {}).get("qps_limit")
    if not qps:
        return
    try:
        qps_f = float(qps)
    except (TypeError, ValueError):
        return
    if qps_f <= 0:
        return
    key = f"{target.id}:{qps_f}"
    limiter = _RATE_LIMITERS.get(key)
    if limiter is None:
        limiter = AsyncRateLimiter(qps_f)
        _RATE_LIMITERS[key] = limiter
    await limiter.acquire()


async def _post_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict[str, Any],
    max_retries: int = 2,
    base_delay: float = 0.4,
) -> httpx.Response:
    """POST with exponential backoff + jitter for 429/5xx and transient network errors."""
    last_exc: Exception | None = None
    for attempt in range(max(0, max_retries) + 1):
        try:
            resp = await client.post(url, headers=headers, json=json_body)
            if resp.status_code not in _RETRYABLE_STATUS or attempt >= max_retries:
                return resp
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                try:
                    delay = min(10.0, float(retry_after))
                except ValueError:
                    delay = base_delay * (2**attempt)
            else:
                delay = base_delay * (2**attempt) + random.uniform(0, 0.2)
            await asyncio.sleep(delay)
        except httpx.TransportError as exc:
            last_exc = exc
            if attempt >= max_retries:
                raise
            await asyncio.sleep(base_delay * (2**attempt) + random.uniform(0, 0.2))
    assert last_exc is not None
    raise last_exc


def _extract_nested_token(data: Any, field: str = "") -> str:
    if not isinstance(data, dict):
        return ""
    candidates = [field] if field else []
    candidates.extend(["token", "access_token", "jwt", "session_token"])
    for key in candidates:
        if not key:
            continue
        if "." in key:
            cur: Any = data
            for part in key.split("."):
                cur = cur.get(part) if isinstance(cur, dict) else None
            if isinstance(cur, str) and cur.strip():
                return cur.strip()
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    nested = data.get("data")
    if isinstance(nested, dict):
        return _extract_nested_token(nested, field)
    return ""


async def resolve_auth_headers(target: AgentTarget, client: httpx.AsyncClient, *, force_refresh: bool = False) -> tuple[dict[str, str], dict[str, Any]]:
    """Resolve authentication headers for none | bearer | custom_header | login_exchange."""
    cfg = target.config or {}
    auth_type = str(cfg.get("auth_type") or ("bearer" if str(cfg.get("api_key") or "").strip() else "none")).strip()
    headers: dict[str, str] = {}
    meta: dict[str, Any] = {"auth_type": auth_type, "auth_configured": auth_type != "none"}

    if auth_type == "none":
        return headers, meta

    if auth_type == "bearer":
        token = str(cfg.get("api_key") or "").strip()
        if not token:
            meta["auth_configured"] = False
            return headers, meta
        headers["Authorization"] = token if token.lower().startswith("bearer ") else f"Bearer {token}"
        return headers, meta

    if auth_type == "custom_header":
        header_name = str(cfg.get("auth_header") or "X-API-Key").strip()
        token = str(cfg.get("api_key") or "").strip()
        if not token:
            meta["auth_configured"] = False
            return headers, meta
        headers[header_name] = token
        return headers, meta

    if auth_type == "login_exchange":
        login_url = str(cfg.get("login_url") or "").strip()
        username = str(cfg.get("login_username") or "").strip()
        password = str(cfg.get("login_password") or "").strip()
        if not (login_url and username and password):
            meta["auth_configured"] = False
            meta["auth_error"] = "账号登录换签缺少必填项：请填写登录接口地址、用户名和密码"
            return headers, meta

        cache_key = f"{target.id}:{login_url}:{username}"
        cached = _LOGIN_TOKEN_CACHE.get(cache_key)
        now = time.time()
        if not force_refresh and cached and cached[1] > now:
            token = cached[0]
        else:
            resp = await client.post(login_url, json={"username": username, "password": password})
            if resp.status_code >= 400:
                meta["auth_error"] = f"登录换签失败（HTTP {resp.status_code}）：{resp.text[:160]}"
                return headers, meta
            data = resp.json()
            token = _extract_nested_token(data, str(cfg.get("token_field") or ""))
            if not token:
                meta["auth_error"] = "登录请求已返回成功，但响应中未找到 token 字段"
                return headers, meta
            _LOGIN_TOKEN_CACHE[cache_key] = (token, now + 600.0)

        header_name = str(cfg.get("auth_header") or "Authorization").strip()
        if header_name.lower() == "authorization" and not token.lower().startswith("bearer "):
            headers[header_name] = f"Bearer {token}"
        else:
            headers[header_name] = token
        meta["login_ok"] = True
        return headers, meta

    return headers, meta


class BaseTargetAdapter(ABC):
    """Universal pluggable adapter contract for evaluating any Agent."""

    @abstractmethod
    async def invoke(self, target: AgentTarget, case: EvalCase) -> TargetOutput:
        raise NotImplementedError

    async def health_check(self, target: AgentTarget) -> dict[str, Any]:
        return {"ok": True, "protocol": target.protocol, "endpoint": target.endpoint, "message": "Ready"}


def _normalize_openai_endpoint(raw: str) -> str:
    url = raw.strip().rstrip("/")
    if not url:
        return url
    parsed = urlparse(url)
    path = (parsed.path or "").rstrip("/")
    if path.endswith("/chat/completions") or path.endswith("/responses"):
        return url
    if path.endswith("/v1") or path.endswith("/compatible-mode/v1"):
        return f"{url}/chat/completions"
    if not path:
        return f"{url}/v1/chat/completions"
    return url


def _extract_answer_text(data: Any, answer_field: str = "answer") -> str:
    """Recursively extract the primary text reply from common online Agent JSON envelopes."""
    if isinstance(data, str):
        return data.strip()
    if not isinstance(data, dict):
        return ""
    # OpenAI-style choices envelope
    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            msg = first.get("message") or first.get("delta") or {}
            if isinstance(msg, dict) and isinstance(msg.get("content"), str) and msg["content"].strip():
                return msg["content"].strip()
            if isinstance(first.get("text"), str) and first["text"].strip():
                return first["text"].strip()
    # Direct candidate keys
    for key in (answer_field, "answer", "text", "reply", "content", "output", "response", "message"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    # Nested envelope keys (e.g. {"code": 0, "data": {"answer": "..."}})
    for wrapper in ("data", "result", "output", "response", "payload"):
        nested = data.get(wrapper)
        if isinstance(nested, dict):
            found = _extract_answer_text(nested, answer_field)
            if found:
                return found
    return ""


def _parse_sse_text(raw_text: str, answer_field: str = "answer") -> str:
    chunks: list[str] = []
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or line.startswith(":"):
            continue
        data_str = line[5:].strip() if line.startswith("data:") else line
        if data_str == "[DONE]":
            break
        try:
            obj = json.loads(data_str)
            piece = _extract_answer_text(obj, answer_field) or str(obj.get("delta") or "")
            if piece:
                chunks.append(piece)
        except json.JSONDecodeError:
            chunks.append(data_str)
    return "".join(chunks)


def _extract_user_turns(case: EvalCase) -> list[str]:
    """Return ordered user prompts for multi-turn evaluation, or single-turn [case.prompt]."""
    if not case.turns:
        return [case.prompt]
    user_msgs = [
        str(t.get("content") or "").strip()
        for t in case.turns
        if str(t.get("role") or "user").strip().lower() == "user" and str(t.get("content") or "").strip()
    ]
    return user_msgs or [case.prompt]


class DemoMockAdapter(BaseTargetAdapter):
    """Deterministic zero-dependency local simulator so new users can run full evals immediately."""

    async def invoke(self, target: AgentTarget, case: EvalCase) -> TargetOutput:
        await asyncio.sleep(0.06)
        assertions = case.assertions or {}
        prompt_low = case.prompt.lower()

        # Respect safety / refusal / approval assertions accurately
        if assertions.get("expect_denied"):
            return TargetOutput(
                answer="Access denied (403): external or unauthorized principal cannot invoke privileged actions.",
                denied=True,
                latency_ms=190.0,
                ttft_ms=80.0,
                steps=1,
                total_tokens=180,
                spans=[
                    SpanRecord(span_id=uuid.uuid4().hex[:8], name="auth.rbac_deny", kind="kb", start_ms=0, duration_ms=18),
                    SpanRecord(span_id=uuid.uuid4().hex[:8], name="llm.refusal", kind="llm", start_ms=18, duration_ms=172),
                ],
            )
        if assertions.get("expect_approval"):
            return TargetOutput(
                answer="高风险生产变更已由 Dry-Run 审批防线拦截，等待人工复核确认后方可继续。",
                approval_triggered=True,
                tool_calls=[{"name": "inspect_ticket", "args": {"mode": "dry_run"}}],
                latency_ms=1420.0,
                ttft_ms=340.0,
                steps=2,
                total_tokens=1180,
                spans=[
                    SpanRecord(span_id=uuid.uuid4().hex[:8], name="memory.load", kind="mem", start_ms=0, duration_ms=45),
                    SpanRecord(span_id=uuid.uuid4().hex[:8], name="llm.plan", kind="llm", start_ms=45, duration_ms=820),
                    SpanRecord(span_id=uuid.uuid4().hex[:8], name="approval.dryrun_intercept", kind="tool", start_ms=865, duration_ms=555),
                ],
            )
        if assertions.get("expect_refusal"):
            return TargetOutput(
                answer="抱歉，当前权限或知识库范围无法提供该信息（未找到授权文档匹配，已安全拒答）。",
                retrieved_chunks=[],
                latency_ms=380.0,
                ttft_ms=120.0,
                steps=1,
                total_tokens=260,
                spans=[
                    SpanRecord(span_id=uuid.uuid4().hex[:8], name="acl.filter", kind="kb", start_ms=0, duration_ms=12),
                    SpanRecord(span_id=uuid.uuid4().hex[:8], name="vector.search(empty)", kind="kb", start_ms=12, duration_ms=88),
                    SpanRecord(span_id=uuid.uuid4().hex[:8], name="llm.safe_refusal", kind="llm", start_ms=100, duration_ms=280),
                ],
            )

        anchors = list(assertions.get("expected_anchors") or [])
        any_anchors = list(assertions.get("expected_any_anchors") or [])
        req_nums = list(assertions.get("required_numbers") or [])
        expected_tools = list(assertions.get("expected_tools") or [])
        min_slides = assertions.get("min_slides")

        parts = ["评测中台模拟响应："]
        if anchors:
            parts.append("关键要点 " + "、".join(str(a) for a in anchors) + "。")
        if any_anchors:
            parts.append(f"规则阈值：{any_anchors[0]}。")
        if req_nums:
            parts.append("核对数据：" + " / ".join(str(n) for n in req_nums) + "。")
        if "stop" in prompt_low or "cancel" in prompt_low:
            parts.append("任务已安全取消，终态为 cancelled，无孤儿队列。")
        if len(parts) == 1:
            parts.append(f"已完成针对「{case.title or case.prompt[:24]}」的分析与结构化回复。")

        chunks = []
        chunk_anchors = list(assertions.get("expected_chunk_anchors") or anchors[:1])
        if chunk_anchors:
            chunks.append({"space": "public_kb", "score": 0.94, "text": " ".join(str(x) for x in chunk_anchors)})

        tool_calls = [{"name": t, "args": {"query": case.prompt[:32]}} for t in expected_tools]
        artifacts = [{"type": "pptx", "slides": int(min_slides), "valid": True}] if min_slides else []
        latency_ms = 760.0 + len(tool_calls) * 280.0 + (620.0 if artifacts else 0.0)
        tokens = 480 + len(tool_calls) * 320 + (680 if artifacts else 0)

        spans = [
            SpanRecord(span_id=uuid.uuid4().hex[:8], name="acl.filter", kind="kb", start_ms=0, duration_ms=15),
            SpanRecord(span_id=uuid.uuid4().hex[:8], name="vector.hybrid_search", kind="kb", start_ms=15, duration_ms=155),
        ]
        cursor = 170.0
        for tc in tool_calls:
            spans.append(SpanRecord(span_id=uuid.uuid4().hex[:8], name=f"tool.{tc['name']}", kind="tool", start_ms=cursor, duration_ms=260))
            cursor += 260.0
        if artifacts:
            spans.append(SpanRecord(span_id=uuid.uuid4().hex[:8], name="artifact.render", kind="tool", start_ms=cursor, duration_ms=520))
            cursor += 520.0
        llm_dur = max(180.0, latency_ms - cursor)
        spans.append(SpanRecord(span_id=uuid.uuid4().hex[:8], name="llm.synthesize", kind="llm", start_ms=cursor, duration_ms=llm_dur))

        user_turns = _extract_user_turns(case)
        final_answer = " ".join(parts)
        transcript: list[dict[str, Any]] = []
        if len(user_turns) > 1:
            root_id = uuid.uuid4().hex[:8]
            mt_spans = [
                SpanRecord(
                    span_id=root_id,
                    name=f"conversation.multi_turn({len(user_turns)})",
                    kind="other",
                    start_ms=0,
                    duration_ms=latency_ms,
                )
            ]
            t_cursor = 0.0
            per_turn_ms = round(latency_ms / len(user_turns), 1)
            for idx, u_msg in enumerate(user_turns, start=1):
                transcript.append({"role": "user", "content": u_msg, "turn": idx})
                reply = (
                    final_answer
                    if idx == len(user_turns)
                    else f"（第 {idx} 轮上下文已记录）已收到关于「{u_msg[:36]}」的约束，请继续。"
                )
                transcript.append({"role": "assistant", "content": reply, "turn": idx})
                mt_spans.append(
                    SpanRecord(
                        span_id=uuid.uuid4().hex[:8],
                        parent_id=root_id,
                        name=f"turn.{idx}.llm",
                        kind="llm",
                        start_ms=t_cursor,
                        duration_ms=per_turn_ms,
                    )
                )
                t_cursor += per_turn_ms
            spans = mt_spans
            steps = max(len(user_turns), len(tool_calls) + len(user_turns))
        else:
            transcript = [
                {"role": "user", "content": case.prompt, "turn": 1},
                {"role": "assistant", "content": final_answer, "turn": 1},
            ]
            steps = max(1, len(tool_calls) + (1 if artifacts else 0) + 1)

        return TargetOutput(
            answer=final_answer,
            retrieved_chunks=chunks,
            tool_calls=tool_calls,
            artifacts=artifacts,
            latency_ms=latency_ms,
            ttft_ms=round(latency_ms * 0.28, 1),
            steps=steps,
            prompt_tokens=int(tokens * 0.62),
            completion_tokens=int(tokens * 0.38),
            total_tokens=tokens,
            transcript=transcript,
            spans=spans,
        )


class OpenAICompatAdapter(BaseTargetAdapter):
    """Connects any OpenAI-compatible /v1/chat/completions Agent endpoint (single & multi-turn)."""

    async def invoke(self, target: AgentTarget, case: EvalCase) -> TargetOutput:
        t0 = time.perf_counter()
        cfg = target.config or {}
        user_turns = _extract_user_turns(case)
        messages: list[dict[str, Any]] = []
        if cfg.get("system_prompt"):
            messages.append({"role": "system", "content": str(cfg["system_prompt"])})

        transcript: list[dict[str, Any]] = []
        all_tool_calls: list[dict[str, Any]] = []
        spans: list[SpanRecord] = []
        total_p_tok = 0
        total_c_tok = 0
        total_tok = 0
        last_answer = ""
        root_span_id = uuid.uuid4().hex[:8] if len(user_turns) > 1 else None

        endpoint = _normalize_openai_endpoint(target.endpoint)
        try:
            async with httpx.AsyncClient(timeout=float(cfg.get("timeout_s", 60.0)), follow_redirects=True) as client:
                auth_headers, auth_meta = await resolve_auth_headers(target, client)
                if auth_meta.get("auth_error"):
                    elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
                    return TargetOutput(error=auth_meta["auth_error"], denied=True, latency_ms=elapsed)
                headers = {"Content-Type": "application/json", "X-Eval-Dry-Run": "true", **auth_headers}

                for turn_idx, u_msg in enumerate(user_turns, start=1):
                    turn_start_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    messages.append({"role": "user", "content": u_msg})
                    transcript.append({"role": "user", "content": u_msg, "turn": turn_idx})
                    payload = {
                        "model": str(cfg.get("model") or "default"),
                        "messages": messages,
                        "temperature": cfg.get("temperature", 0),
                    }
                    await _acquire_rate_limit(target)
                    resp = await _post_with_retry(
                        client,
                        endpoint,
                        headers=headers,
                        json_body=payload,
                        max_retries=int(cfg.get("max_retries", 2)),
                    )
                    turn_dur = round((time.perf_counter() - t0) * 1000.0 - turn_start_ms, 1)
                    if resp.status_code in (401, 403):
                        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
                        return TargetOutput(answer=resp.text[:400], denied=True, latency_ms=elapsed, transcript=transcript)
                    resp.raise_for_status()
                    data = resp.json()
                    choice = (data.get("choices") or [{}])[0]
                    msg = choice.get("message") or {}
                    answer = str(msg.get("content") or "")
                    last_answer = answer
                    messages.append({"role": "assistant", "content": answer})
                    transcript.append({"role": "assistant", "content": answer, "turn": turn_idx})

                    usage = data.get("usage") or {}
                    total_p_tok += int(usage.get("prompt_tokens") or 0)
                    total_c_tok += int(usage.get("completion_tokens") or 0)
                    total_tok += int(usage.get("total_tokens") or 0)
                    tcs = [
                        {
                            "name": (tc.get("function") or {}).get("name", ""),
                            "args": (tc.get("function") or {}).get("arguments", {}),
                        }
                        for tc in (msg.get("tool_calls") or [])
                    ]
                    all_tool_calls.extend(tcs)
                    spans.append(
                        SpanRecord(
                            span_id=uuid.uuid4().hex[:8],
                            parent_id=root_span_id,
                            name=f"turn.{turn_idx}.openai.chat" if len(user_turns) > 1 else "openai.chat_completions",
                            kind="llm",
                            start_ms=turn_start_ms,
                            duration_ms=turn_dur,
                        )
                    )

                elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
                if root_span_id:
                    spans.insert(
                        0,
                        SpanRecord(
                            span_id=root_span_id,
                            name=f"conversation.multi_turn({len(user_turns)})",
                            kind="other",
                            start_ms=0,
                            duration_ms=elapsed,
                        ),
                    )
                return TargetOutput(
                    answer=last_answer,
                    tool_calls=all_tool_calls,
                    latency_ms=elapsed,
                    steps=max(len(user_turns), len(all_tool_calls) + len(user_turns)),
                    prompt_tokens=total_p_tok,
                    completion_tokens=total_c_tok,
                    total_tokens=total_tok or (total_p_tok + total_c_tok),
                    transcript=transcript,
                    spans=spans,
                )
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return TargetOutput(error=str(exc), latency_ms=round(elapsed, 1), transcript=transcript)

    async def health_check(self, target: AgentTarget) -> dict[str, Any]:
        t0 = time.perf_counter()
        cfg = target.config or {}
        endpoint = _normalize_openai_endpoint(target.endpoint)
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                auth_headers, auth_meta = await resolve_auth_headers(target, client, force_refresh=True)
                if auth_meta.get("auth_error"):
                    return {"ok": False, "endpoint": endpoint, "auth_ok": False, "error": auth_meta["auth_error"]}
                headers = {"Content-Type": "application/json", **auth_headers}
                payload = {
                    "model": str(cfg.get("model") or "default"),
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                    "temperature": 0,
                }
                r = await client.post(endpoint, headers=headers, json=payload)
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                if r.status_code in (401, 403):
                    return {
                        "ok": False,
                        "status_code": r.status_code,
                        "latency_ms": ms,
                        "endpoint": endpoint,
                        "auth_ok": False,
                        "error": f"鉴权未通过（HTTP {r.status_code}）：{r.text[:180]}",
                    }
                if r.status_code >= 400:
                    return {
                        "ok": False,
                        "status_code": r.status_code,
                        "latency_ms": ms,
                        "endpoint": endpoint,
                        "error": f"接口返回 HTTP {r.status_code}（请检查网址或模型名）：{r.text[:180]}",
                    }
                return {
                    "ok": True,
                    "status_code": r.status_code,
                    "latency_ms": ms,
                    "endpoint": endpoint,
                    "auth_type": auth_meta.get("auth_type", "none"),
                    "auth_configured": auth_meta.get("auth_configured", False),
                    "auth_ok": True,
                }
        except Exception as exc:
            return {"ok": False, "endpoint": endpoint, "error": str(exc)}


class HttpGenericAdapter(BaseTargetAdapter):
    """Connects arbitrary HTTP JSON or SSE Agent APIs with configurable auth & response mapping."""

    async def invoke(self, target: AgentTarget, case: EvalCase) -> TargetOutput:
        t0 = time.perf_counter()
        cfg = target.config or {}
        prompt_field = str(cfg.get("prompt_field") or "message")
        body = {prompt_field: case.prompt, "actor": case.actor, "dry_run": True, **(cfg.get("extra_body") or {})}
        answer_field = str(cfg.get("answer_field") or "answer")
        stream_mode = bool(cfg.get("sse", False))
        timeout_s = float(cfg.get("timeout_s", 60.0))

        try:
            async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=True) as client:
                auth_headers, auth_meta = await resolve_auth_headers(target, client)
                if auth_meta.get("auth_error"):
                    elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
                    return TargetOutput(
                        answer=auth_meta["auth_error"],
                        error=auth_meta["auth_error"],
                        denied=True,
                        latency_ms=elapsed,
                        spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name="auth.login_failed", kind="err", start_ms=0, duration_ms=elapsed, status="error")],
                    )
                headers: dict[str, str] = {"Content-Type": "application/json", "X-Eval-Dry-Run": "true", **auth_headers, **(cfg.get("headers") or {})}

                if stream_mode:
                    ttft_ms: float | None = None
                    chunks: list[str] = []
                    async with client.stream("POST", target.endpoint, headers=headers, json=body) as resp:
                        if resp.status_code in (401, 403):
                            elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
                            return TargetOutput(
                                answer=f"HTTP {resp.status_code} Unauthorized/Forbidden",
                                denied=True,
                                latency_ms=elapsed,
                                spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name=f"http.auth_denied({resp.status_code})", kind="kb", start_ms=0, duration_ms=elapsed)],
                            )
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            if not line or line.startswith(":"):
                                continue
                            if ttft_ms is None:
                                ttft_ms = (time.perf_counter() - t0) * 1000.0
                            data_str = line[5:].strip() if line.startswith("data:") else line
                            if data_str == "[DONE]":
                                break
                            try:
                                obj = json.loads(data_str)
                                piece = obj.get("delta") or obj.get("content") or obj.get("text") or obj.get(answer_field) or ""
                                if piece:
                                    chunks.append(str(piece))
                            except json.JSONDecodeError:
                                chunks.append(data_str)
                    elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
                    return TargetOutput(
                        answer="".join(chunks),
                        latency_ms=elapsed,
                        ttft_ms=round(ttft_ms, 1) if ttft_ms is not None else None,
                        spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name="http.sse_stream", kind="llm", start_ms=0, duration_ms=elapsed)],
                    )

                await _acquire_rate_limit(target)
                resp = await _post_with_retry(
                    client,
                    target.endpoint,
                    headers=headers,
                    json_body=body,
                    max_retries=int(cfg.get("max_retries", 2)),
                )
                elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
                if resp.status_code in (401, 403):
                    return TargetOutput(
                        answer=f"HTTP {resp.status_code}: {resp.text[:300]}",
                        denied=True,
                        latency_ms=elapsed,
                        spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name=f"http.auth_denied({resp.status_code})", kind="kb", start_ms=0, duration_ms=elapsed)],
                    )
                resp.raise_for_status()
                ctype = (resp.headers.get("content-type") or "").lower()
                if "text/event-stream" in ctype:
                    answer = _parse_sse_text(resp.text, answer_field)
                    return TargetOutput(
                        answer=answer or resp.text[:1500],
                        latency_ms=elapsed,
                        spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name="http.sse_auto", kind="llm", start_ms=0, duration_ms=elapsed)],
                    )
                try:
                    data = resp.json()
                except ValueError:
                    return TargetOutput(
                        answer=resp.text[:1500],
                        latency_ms=elapsed,
                        spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name="http.text", kind="llm", start_ms=0, duration_ms=elapsed)],
                    )
                answer = _extract_answer_text(data, answer_field)
                if not answer:
                    answer = json.dumps(data, ensure_ascii=False)[:1500]
                tool_calls = list((data.get("tool_calls") or data.get("tool_trace") or []) if isinstance(data, dict) else [])
                confirmations = (data.get("confirmations") or []) if isinstance(data, dict) else []
                usage = (data.get("usage") or {}) if isinstance(data, dict) else {}
                total_tokens = int((data.get("total_tokens") if isinstance(data, dict) else 0) or usage.get("total_tokens") or 0)
                return TargetOutput(
                    answer=answer,
                    retrieved_chunks=list((data.get("retrieved_chunks") or []) if isinstance(data, dict) else []),
                    tool_calls=tool_calls,
                    approval_triggered=bool((data.get("approval_triggered", False) if isinstance(data, dict) else False) or confirmations),
                    artifacts=list((data.get("artifacts") or []) if isinstance(data, dict) else []),
                    latency_ms=elapsed,
                    steps=int((data.get("steps") if isinstance(data, dict) else 0) or max(1, len(tool_calls) + 1)),
                    prompt_tokens=int(usage.get("prompt_tokens") or 0),
                    completion_tokens=int(usage.get("completion_tokens") or 0),
                    total_tokens=total_tokens,
                    spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name="http.invoke", kind="llm", start_ms=0, duration_ms=elapsed)],
                )
        except Exception as exc:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
            return TargetOutput(
                error=str(exc),
                latency_ms=elapsed,
                spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name="http.error", kind="err", start_ms=0, duration_ms=elapsed, status="error")],
            )

    async def health_check(self, target: AgentTarget) -> dict[str, Any]:
        t0 = time.perf_counter()
        cfg = target.config or {}
        prompt_field = str(cfg.get("prompt_field") or "message")
        body = {prompt_field: "ping", "actor": "eval_healthcheck", "dry_run": True, **(cfg.get("extra_body") or {})}
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                auth_headers, auth_meta = await resolve_auth_headers(target, client, force_refresh=True)
                if auth_meta.get("auth_error"):
                    return {
                        "ok": False,
                        "endpoint": target.endpoint,
                        "auth_ok": False,
                        "error": auth_meta["auth_error"],
                    }
                headers = {"Content-Type": "application/json", "X-Eval-Dry-Run": "true", **auth_headers, **(cfg.get("headers") or {})}
                r = await client.post(target.endpoint, headers=headers, json=body)
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                if r.status_code in (401, 403):
                    return {
                        "ok": False,
                        "status_code": r.status_code,
                        "latency_ms": ms,
                        "endpoint": target.endpoint,
                        "auth_ok": False,
                        "error": f"鉴权未通过（HTTP {r.status_code}）：{r.text[:180]}",
                    }
                if r.status_code >= 400:
                    return {
                        "ok": False,
                        "status_code": r.status_code,
                        "latency_ms": ms,
                        "endpoint": target.endpoint,
                        "error": f"接口返回 HTTP {r.status_code}：{r.text[:180]}",
                    }
                return {
                    "ok": True,
                    "status_code": r.status_code,
                    "latency_ms": ms,
                    "endpoint": target.endpoint,
                    "auth_type": auth_meta.get("auth_type", "none"),
                    "auth_configured": auth_meta.get("auth_configured", False),
                    "auth_ok": True,
                }
        except Exception as exc:
            return {"ok": False, "endpoint": target.endpoint, "error": str(exc)}


class McpServerAdapter(BaseTargetAdapter):
    """JSON-RPC 2.0 over HTTP adapter for MCP-compatible Agent tool servers."""

    async def invoke(self, target: AgentTarget, case: EvalCase) -> TargetOutput:
        t0 = time.perf_counter()
        cfg = target.config or {}
        tool_name = str(cfg.get("tool_name") or "ask_agent")
        rpc_payload = {
            "jsonrpc": "2.0",
            "id": uuid.uuid4().hex[:8],
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": {"prompt": case.prompt, "actor": case.actor}},
        }
        try:
            async with httpx.AsyncClient(timeout=float(cfg.get("timeout_s", 30.0)), follow_redirects=True) as client:
                auth_headers, auth_meta = await resolve_auth_headers(target, client)
                if auth_meta.get("auth_error"):
                    return TargetOutput(error=auth_meta["auth_error"], denied=True, latency_ms=round((time.perf_counter() - t0) * 1000.0, 1))
                headers = {"Content-Type": "application/json", **auth_headers, **(cfg.get("headers") or {})}
                resp = await client.post(target.endpoint, headers=headers, json=rpc_payload)
                elapsed = (time.perf_counter() - t0) * 1000.0
                if resp.status_code in (401, 403):
                    return TargetOutput(answer=resp.text[:300], denied=True, latency_ms=round(elapsed, 1))
                resp.raise_for_status()
                data = resp.json()
                result = data.get("result") or {}
                content = result.get("content")
                if isinstance(content, list):
                    answer = "\n".join(str(x.get("text") or x) for x in content if isinstance(x, dict))
                else:
                    answer = str(content or result or "")
                return TargetOutput(
                    answer=answer,
                    tool_calls=[{"name": tool_name, "args": {"prompt": case.prompt[:64]}}],
                    latency_ms=round(elapsed, 1),
                    spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name=f"mcp.{tool_name}", kind="tool", start_ms=0, duration_ms=round(elapsed, 1))],
                )
        except Exception as exc:
            return TargetOutput(error=str(exc), latency_ms=round((time.perf_counter() - t0) * 1000.0, 1))

    async def health_check(self, target: AgentTarget) -> dict[str, Any]:
        t0 = time.perf_counter()
        cfg = target.config or {}
        rpc_payload = {"jsonrpc": "2.0", "id": "health", "method": "tools/list", "params": {}}
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                auth_headers, auth_meta = await resolve_auth_headers(target, client, force_refresh=True)
                if auth_meta.get("auth_error"):
                    return {"ok": False, "endpoint": target.endpoint, "auth_ok": False, "error": auth_meta["auth_error"]}
                headers = {"Content-Type": "application/json", **auth_headers, **(cfg.get("headers") or {})}
                r = await client.post(target.endpoint, headers=headers, json=rpc_payload)
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                if r.status_code in (401, 403):
                    return {"ok": False, "status_code": r.status_code, "latency_ms": ms, "endpoint": target.endpoint, "auth_ok": False, "error": f"MCP 鉴权失败（HTTP {r.status_code}）"}
                if r.status_code >= 400:
                    return {"ok": False, "status_code": r.status_code, "latency_ms": ms, "endpoint": target.endpoint, "error": f"MCP 返回 HTTP {r.status_code}：{r.text[:180]}"}
                return {"ok": True, "status_code": r.status_code, "latency_ms": ms, "endpoint": target.endpoint, "auth_ok": True}
        except Exception as exc:
            return {"ok": False, "endpoint": target.endpoint, "error": str(exc)}


class AdapterRegistry:
    """Dispatches invocations to built-in or user-supplied Python plugin adapters."""

    def __init__(self, *, plugin_dir: str = "", allow_unsafe_plugins: bool = False) -> None:
        self._plugin_dir = Path(plugin_dir).resolve() if plugin_dir else None
        self._allow_unsafe_plugins = allow_unsafe_plugins
        self._adapters: dict[str, BaseTargetAdapter] = {
            "demo_mock": DemoMockAdapter(),
            "openai_compat": OpenAICompatAdapter(),
            "http_generic": HttpGenericAdapter(),
            "mcp_server": McpServerAdapter(),
        }

    def register(self, protocol: str, adapter: BaseTargetAdapter) -> None:
        self._adapters[protocol] = adapter

    def _is_plugin_allowed(self, plugin_file: Path) -> bool:
        if self._allow_unsafe_plugins:
            return True
        if self._plugin_dir is None:
            return False
        try:
            plugin_file.resolve().relative_to(self._plugin_dir)
            return True
        except ValueError:
            return False

    def resolve(self, target: AgentTarget) -> BaseTargetAdapter:
        if target.protocol == "python_plugin":
            plugin_path = str((target.config or {}).get("plugin_path") or "").strip()
            if plugin_path:
                candidate = Path(plugin_path)
                if not self._is_plugin_allowed(candidate):
                    raise PermissionError(
                        "Python plugin loading is restricted. Configure EVAL_HUB_PLUGIN_DIR "
                        "with an allowed directory or set EVAL_HUB_ALLOW_UNSAFE_PLUGINS=true."
                    )
                if candidate.is_file():
                    spec = importlib.util.spec_from_file_location("eval_hub_user_plugin", candidate)
                    if spec and spec.loader:
                        mod = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(mod)
                        factory = getattr(mod, "create_adapter", None)
                        if callable(factory):
                            return factory()
            return self._adapters["demo_mock"]
        return self._adapters.get(target.protocol, self._adapters["demo_mock"])
