from __future__ import annotations

import atexit
import contextvars
import functools
import inspect
import queue
import threading
import time
import uuid
from typing import Any, Callable

import httpx

_CURRENT_TRACE: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("_eval_hub_trace", default=None)
_CURRENT_SPAN_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("_eval_hub_span_id", default=None)


def _to_otlp_attr(key: str, val: Any) -> dict[str, Any]:
    if isinstance(val, bool):
        return {"key": key, "value": {"boolValue": val}}
    if isinstance(val, int):
        return {"key": key, "value": {"intValue": val}}
    if isinstance(val, float):
        return {"key": key, "value": {"doubleValue": val}}
    return {"key": key, "value": {"stringValue": str(val)}}


def _extract_input_preview(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> str:
    """Extract meaningful call input, automatically skipping bound `self`/`cls` and supporting kwargs."""
    try:
        sig = inspect.signature(fn)
        bound = sig.bind_partial(*args, **kwargs)
        items = [(k, v) for k, v in bound.arguments.items() if k not in ("self", "cls")]
        if not items:
            return ""
        if len(items) == 1:
            return str(items[0][1])[:500]
        return ", ".join(f"{k}={str(v)[:180]}" for k, v in items)[:500]
    except Exception:
        if args:
            first = args[1] if len(args) > 1 and hasattr(args[0], fn.__name__) else args[0]
            return str(first)[:500]
        if kwargs:
            return str(kwargs)[:500]
        return ""


class _AsyncBatchExporter:
    """Non-blocking daemon thread exporter so tracing NEVER blocks production latency."""

    def __init__(self, maxsize: int = 1024) -> None:
        self._q: queue.Queue[tuple[str, dict[str, str], dict[str, Any], float] | None] = queue.Queue(maxsize=maxsize)
        self._started = False
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def _ensure_started(self) -> None:
        if self._started:
            return
        with self._lock:
            if self._started:
                return
            self._started = True
            self._thread = threading.Thread(target=self._worker, name="eval-hub-otlp-exporter", daemon=True)
            self._thread.start()
            atexit.register(self.shutdown)

    def enqueue(self, endpoint: str, headers: dict[str, str], payload: dict[str, Any], timeout_s: float) -> None:
        self._ensure_started()
        try:
            self._q.put_nowait((endpoint, headers, payload, timeout_s))
        except queue.Full:
            pass  # Drop telemetry rather than backpressuring production traffic

    def _worker(self) -> None:
        with httpx.Client() as client:
            while True:
                item = self._q.get()
                if item is None:
                    self._q.task_done()
                    break
                endpoint, headers, payload, timeout_s = item
                try:
                    client.post(endpoint, headers=headers, json=payload, timeout=timeout_s)
                except Exception:
                    pass
                finally:
                    self._q.task_done()

    def shutdown(self) -> None:
        if not self._started:
            return
        try:
            self._q.put_nowait(None)
            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=1.5)
        except Exception:
            pass


_BG_EXPORTER = _AsyncBatchExporter()


class EvalHubTracer:
    """Spec-compliant OpenTelemetry OTLP/HTTP JSON client for non-blocking Agent tracing."""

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
        res_map: dict[str, Any] = {"service.name": service_name or self.service_name}
        if session_id:
            res_map["session.id"] = session_id
        if user_id:
            res_map["enduser.id"] = user_id
        if extra_resource_attrs:
            res_map.update(extra_resource_attrs)
        return {
            "resourceSpans": [
                {
                    "resource": {"attributes": [_to_otlp_attr(k, v) for k, v in res_map.items()]},
                    "scopeSpans": [
                        {
                            "scope": {"name": "eval_hub.sdk", "version": "0.2.0"},
                            "spans": spans,
                        }
                    ],
                }
            ]
        }

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        return headers

    def flush(self, payload: dict[str, Any]) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout_s) as client:
            resp = client.post(self.endpoint, headers=self._headers(), json=payload)
            resp.raise_for_status()
            return resp.json()

    def flush_background(self, payload: dict[str, Any]) -> None:
        _BG_EXPORTER.enqueue(self.endpoint, self._headers(), payload, self.timeout_s)

    async def aflush(self, payload: dict[str, Any]) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            resp = await client.post(self.endpoint, headers=self._headers(), json=payload)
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
    non_blocking: bool = True,
    on_flush: Callable[[dict[str, Any]], Any] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator capturing nested sync/async spans as spec-compliant OTLP/HTTP JSON."""

    def _build_span(
        *,
        trace_id: str,
        span_id: str,
        parent_id: str | None,
        span_name: str,
        span_kind: str,
        start_ns: int,
        end_ns: int,
        status_code: str,
        attrs: dict[str, Any],
    ) -> dict[str, Any]:
        all_attrs = {"eval.span_kind": span_kind, **attrs}
        return {
            "traceId": trace_id,
            "spanId": span_id,
            "parentSpanId": parent_id or "",
            "name": span_name,
            "kind": 1,  # OTLP SPAN_KIND_INTERNAL
            "startTimeUnixNano": str(start_ns),
            "endTimeUnixNano": str(max(start_ns, end_ns)),
            "status": {"code": 2 if status_code == "ERROR" else 1},
            "attributes": [_to_otlp_attr(k, v) for k, v in all_attrs.items()],
        }

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        span_name = name or fn.__name__

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                ctx = _CURRENT_TRACE.get()
                is_root = ctx is None
                if is_root:
                    ctx = {"trace_id": uuid.uuid4().hex, "spans": []}
                    trace_tok = _CURRENT_TRACE.set(ctx)
                else:
                    trace_tok = None

                parent_id = _CURRENT_SPAN_ID.get()
                span_id = uuid.uuid4().hex[:16]
                span_tok = _CURRENT_SPAN_ID.set(span_id)
                start_ns = time.time_ns()
                status = "OK"
                attrs: dict[str, Any] = {}
                inp = _extract_input_preview(fn, args, kwargs)
                if inp:
                    attrs["input.value"] = inp
                try:
                    result = await fn(*args, **kwargs)
                    attrs["output.value"] = str(result)[:500]
                    return result
                except Exception as exc:
                    status = "ERROR"
                    attrs["error.message"] = str(exc)
                    raise
                finally:
                    ctx["spans"].append(
                        _build_span(
                            trace_id=ctx["trace_id"],
                            span_id=span_id,
                            parent_id=parent_id,
                            span_name=span_name,
                            span_kind=kind,
                            start_ns=start_ns,
                            end_ns=time.time_ns(),
                            status_code=status,
                            attrs=attrs,
                        )
                    )
                    _CURRENT_SPAN_ID.reset(span_tok)
                    if is_root and trace_tok is not None:
                        _CURRENT_TRACE.reset(trace_tok)
                        tracer = EvalHubTracer(endpoint, service_name=service_name, api_token=api_token)
                        payload = tracer.build_otlp_payload(ctx["trace_id"], ctx["spans"], session_id=session_id)
                        if on_flush is not None:
                            on_flush(payload)
                        elif auto_flush:
                            if non_blocking:
                                tracer.flush_background(payload)
                            else:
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
                ctx = {"trace_id": uuid.uuid4().hex, "spans": []}
                trace_tok = _CURRENT_TRACE.set(ctx)
            else:
                trace_tok = None

            parent_id = _CURRENT_SPAN_ID.get()
            span_id = uuid.uuid4().hex[:16]
            span_tok = _CURRENT_SPAN_ID.set(span_id)
            start_ns = time.time_ns()
            status = "OK"
            attrs: dict[str, Any] = {}
            inp = _extract_input_preview(fn, args, kwargs)
            if inp:
                attrs["input.value"] = inp
            try:
                result = fn(*args, **kwargs)
                attrs["output.value"] = str(result)[:500]
                return result
            except Exception as exc:
                status = "ERROR"
                attrs["error.message"] = str(exc)
                raise
            finally:
                ctx["spans"].append(
                    _build_span(
                        trace_id=ctx["trace_id"],
                        span_id=span_id,
                        parent_id=parent_id,
                        span_name=span_name,
                        span_kind=kind,
                        start_ns=start_ns,
                        end_ns=time.time_ns(),
                        status_code=status,
                        attrs=attrs,
                    )
                )
                _CURRENT_SPAN_ID.reset(span_tok)
                if is_root and trace_tok is not None:
                    _CURRENT_TRACE.reset(trace_tok)
                    tracer = EvalHubTracer(endpoint, service_name=service_name, api_token=api_token)
                    payload = tracer.build_otlp_payload(ctx["trace_id"], ctx["spans"], session_id=session_id)
                    if on_flush is not None:
                        on_flush(payload)
                    elif auto_flush:
                        if non_blocking:
                            tracer.flush_background(payload)
                        else:
                            try:
                                tracer.flush(payload)
                            except Exception:
                                pass

        return sync_wrapper

    return decorator
