from __future__ import annotations

import asyncio
import contextvars
import functools
import inspect
import time
import uuid
from typing import Any, Callable

import httpx

_CURRENT_TRACE: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("_eval_hub_trace", default=None)
_CURRENT_SPAN_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("_eval_hub_span_id", default=None)


class EvalHubTracer:
    """Lightweight OTLP/HTTP JSON client for zero-boilerplate Agent tracing."""

    def __init__(
        self,
        endpoint: str = "http://localhost:9999/api/otel/v1/traces",
        *,
        service_name: str = "my-agent",
        api_token: str = "",
        timeout_s: float = 5.0,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.service_name = service_name
        self.api_token = api_token
        self.timeout_s = timeout_s

    def build_otlp_payload(
        self,
        trace_id: str,
        spans: list[dict[str, Any]],
        *,
        service_name: str | None = None,
        session_id: str = "",
        user_id: str = "",
        extra_resource_attrs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        res_attrs: dict[str, Any] = {"service.name": service_name or self.service_name}
        if session_id:
            res_attrs["session.id"] = session_id
        if user_id:
            res_attrs["enduser.id"] = user_id
        if extra_resource_attrs:
            res_attrs.update(extra_resource_attrs)
        return {
            "resourceSpans": [
                {
                    "resource": {"attributes": res_attrs},
                    "scopeSpans": [
                        {
                            "scope": {"name": "eval_hub.sdk"},
                            "spans": spans,
                        }
                    ],
                }
            ]
        }

    def flush(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        with httpx.Client(timeout=self.timeout_s) as client:
            resp = client.post(self.endpoint, headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()

    async def aflush(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            resp = await client.post(self.endpoint, headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()


def traceable(
    *,
    name: str = "",
    kind: str = "other",
    service_name: str = "my-agent",
    endpoint: str = "http://localhost:9999/api/otel/v1/traces",
    api_token: str = "",
    session_id: str = "",
    auto_flush: bool = True,
    on_flush: Callable[[dict[str, Any]], Any] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator that automatically captures nested sync/async spans and flushes OTLP JSON."""

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        span_name = name or fn.__name__

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                ctx = _CURRENT_TRACE.get()
                is_root = ctx is None
                if is_root:
                    ctx = {"trace_id": uuid.uuid4().hex, "t0": time.perf_counter(), "spans": []}
                    trace_tok = _CURRENT_TRACE.set(ctx)
                else:
                    trace_tok = None

                parent_id = _CURRENT_SPAN_ID.get()
                span_id = uuid.uuid4().hex[:8]
                span_tok = _CURRENT_SPAN_ID.set(span_id)
                start_ms = round((time.perf_counter() - ctx["t0"]) * 1000.0, 2)
                status = "OK"
                attrs: dict[str, Any] = {}
                if args:
                    attrs["input.value"] = str(args[0])[:500]
                try:
                    result = await fn(*args, **kwargs)
                    attrs["output.value"] = str(result)[:500]
                    return result
                except Exception as exc:
                    status = "ERROR"
                    attrs["error.message"] = str(exc)
                    raise
                finally:
                    dur_ms = max(0.0, round((time.perf_counter() - ctx["t0"]) * 1000.0 - start_ms, 2))
                    ctx["spans"].append(
                        {
                            "traceId": ctx["trace_id"],
                            "spanId": span_id,
                            "parentSpanId": parent_id or "",
                            "name": span_name,
                            "kind": kind,
                            "startTimeMs": start_ms,
                            "durationMs": dur_ms,
                            "status": {"code": status},
                            "attributes": attrs,
                        }
                    )
                    _CURRENT_SPAN_ID.reset(span_tok)
                    if is_root and trace_tok is not None:
                        _CURRENT_TRACE.reset(trace_tok)
                        tracer = EvalHubTracer(endpoint, service_name=service_name, api_token=api_token)
                        payload = tracer.build_otlp_payload(ctx["trace_id"], ctx["spans"], session_id=session_id)
                        if on_flush is not None:
                            on_flush(payload)
                        elif auto_flush:
                            try:
                                await tracer.aflush(payload)
                            except Exception:
                                pass

            return async_wrapper

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            ctx = _CURRENT_TRACE.get()
            is_root = ctx is None
            if is_root:
                ctx = {"trace_id": uuid.uuid4().hex, "t0": time.perf_counter(), "spans": []}
                trace_tok = _CURRENT_TRACE.set(ctx)
            else:
                trace_tok = None

            parent_id = _CURRENT_SPAN_ID.get()
            span_id = uuid.uuid4().hex[:8]
            span_tok = _CURRENT_SPAN_ID.set(span_id)
            start_ms = round((time.perf_counter() - ctx["t0"]) * 1000.0, 2)
            status = "OK"
            attrs: dict[str, Any] = {}
            if args:
                attrs["input.value"] = str(args[0])[:500]
            try:
                result = fn(*args, **kwargs)
                attrs["output.value"] = str(result)[:500]
                return result
            except Exception as exc:
                status = "ERROR"
                attrs["error.message"] = str(exc)
                raise
            finally:
                dur_ms = max(0.0, round((time.perf_counter() - ctx["t0"]) * 1000.0 - start_ms, 2))
                ctx["spans"].append(
                    {
                        "traceId": ctx["trace_id"],
                        "spanId": span_id,
                        "parentSpanId": parent_id or "",
                        "name": span_name,
                        "kind": kind,
                        "startTimeMs": start_ms,
                        "durationMs": dur_ms,
                        "status": {"code": status},
                        "attributes": attrs,
                    }
                )
                _CURRENT_SPAN_ID.reset(span_tok)
                if is_root and trace_tok is not None:
                    _CURRENT_TRACE.reset(trace_tok)
                    tracer = EvalHubTracer(endpoint, service_name=service_name, api_token=api_token)
                    payload = tracer.build_otlp_payload(ctx["trace_id"], ctx["spans"], session_id=session_id)
                    if on_flush is not None:
                        on_flush(payload)
                    elif auto_flush:
                        try:
                            tracer.flush(payload)
                        except Exception:
                            pass

        return sync_wrapper

    return decorator
