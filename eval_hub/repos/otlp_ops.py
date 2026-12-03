from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select

from ..db import (
    AgentTargetRow,
    AnnotationRow,
    Database,
    DatasetBindingRow,
    DatasetRow,
    DatasetSnapshotRow,
    EvalCaseRow,
    EvalResultRow,
    EvalRunRow,
    EvalScheduleRow,
    IngestedTraceRow,
    JudgeTemplateRow,
    OnlineEvalRuleRow,
    ProjectRow,
    PromptTemplateRow,
)
from ..pricing import estimate_cost_usd
from ._helpers import _short_id, _utc_now
from ..schemas import (
    AgentTarget,
    AgentTargetCreate,
    AgentTargetUpdate,
    AnnotationAlignmentSummary,
    AnnotationCreate,
    AnnotationInfo,
    AnnotationQueueItem,
    AnnotationQueueResponse,
    DatasetCreate,
    DatasetInfo,
    EvalCase,
    EvalCaseInput,
    EvalCaseUpdate,
    EvalResultRecord,
    EvalRunInfo,
    EvalScheduleCreate,
    EvalScheduleInfo,
    EvalScheduleUpdate,
    IngestedTraceInfo,
    JudgeTemplateCreate,
    JudgeTemplateInfo,
    JudgeTemplateUpdate,
    OnlineEvalRuleCreate,
    OnlineEvalRuleInfo,
    OnlineEvalRuleUpdate,
    ProjectCreate,
    ProjectInfo,
    PromoteToDatasetRequest,
    PromptTemplateCreate,
    PromptTemplateInfo,
    RunDiffItem,
    RunDiffResponse,
    RunStatusResponse,
    RunSummary,
    ScoreItem,
    SpanRecord,
    TrialRecord,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class OtlpOpsRepoMixin:
    # ------------------------- OTLP Trace Ingestion -------------------------
    @staticmethod
    def _parse_otel_attrs(raw: Any) -> dict[str, Any]:
        if isinstance(raw, dict):
            return dict(raw)
        if not isinstance(raw, list):
            return {}
        out: dict[str, Any] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            k = str(item.get("key") or "").strip()
            if not k:
                continue
            val_obj = item.get("value")
            if isinstance(val_obj, dict):
                for vk in ("stringValue", "intValue", "doubleValue", "boolValue"):
                    if vk in val_obj:
                        out[k] = val_obj[vk]
                        break
            elif val_obj is not None:
                out[k] = val_obj
        return out

    @staticmethod
    def _infer_span_kind(name: str, attrs: dict[str, Any], status: str) -> str:
        if status == "error":
            return "err"
        low = name.lower()
        if any(k.startswith("gen_ai.") for k in attrs) or any(w in low for w in ("llm", "chat", "openai", "completion", "generate")):
            return "llm"
        if any(w in low for w in ("tool", "mcp", "function", "exec")):
            return "tool"
        if any(w in low for w in ("retriev", "vector", "kb", "search", "acl", "rerank", "rag")):
            return "kb"
        if any(w in low for w in ("mem", "cache", "history", "session")):
            return "mem"
        return "other"

    def ingest_otlp_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Ingest standard OpenTelemetry OTLP/HTTP JSON traces and merge nested spans."""
        resource_spans = payload.get("resourceSpans") or []
        grouped: dict[str, dict[str, Any]] = {}
        ingested_span_count = 0

        for rs in resource_spans:
            if not isinstance(rs, dict):
                continue
            res_attrs = self._parse_otel_attrs((rs.get("resource") or {}).get("attributes"))
            service_name = str(res_attrs.get("service.name") or "unknown")
            for ss in rs.get("scopeSpans") or []:
                if not isinstance(ss, dict):
                    continue
                raw_spans = ss.get("spans") or []
                for sp in raw_spans:
                    if not isinstance(sp, dict):
                        continue
                    trace_id = str(sp.get("traceId") or uuid.uuid4().hex)
                    span_id = str(sp.get("spanId") or uuid.uuid4().hex[:8])
                    parent_id = str(sp.get("parentSpanId") or "").strip() or None
                    name = str(sp.get("name") or "span")
                    attrs = self._parse_otel_attrs(sp.get("attributes"))
                    st_obj = sp.get("status") or {}
                    st_code = str(st_obj.get("code") or "").upper()
                    status = "error" if st_code in ("ERROR", "STATUS_CODE_ERROR", "2") else "ok"

                    # Compute relative ms timings
                    if "startTimeUnixNano" in sp and "endTimeUnixNano" in sp:
                        start_ns = int(sp["startTimeUnixNano"])
                        end_ns = int(sp["endTimeUnixNano"])
                        dur_ms = max(0.0, round((end_ns - start_ns) / 1_000_000.0, 2))
                        raw_start_ns: int | None = start_ns
                        start_ms = 0.0
                    else:
                        raw_start_ns = None
                        start_ms = float(sp.get("startTimeMs") or 0.0)
                        dur_ms = float(sp.get("durationMs") or 0.0)

                    kind = str(sp.get("kind") or "")
                    if kind not in ("llm", "tool", "kb", "mem", "err", "other"):
                        kind = self._infer_span_kind(name, attrs, status)

                    bucket = grouped.setdefault(
                        trace_id,
                        {
                            "service_name": service_name,
                            "resource_attributes": res_attrs,
                            "spans": [],
                            "min_ns": None,
                        },
                    )
                    if raw_start_ns is not None:
                        if bucket["min_ns"] is None or raw_start_ns < bucket["min_ns"]:
                            bucket["min_ns"] = raw_start_ns
                    bucket["spans"].append(
                        {
                            "span_id": span_id,
                            "parent_id": parent_id,
                            "name": name,
                            "kind": kind,
                            "start_ms": start_ms,
                            "raw_start_ns": raw_start_ns,
                            "duration_ms": dur_ms,
                            "status": status,
                            "attributes": attrs,
                        }
                    )
                    ingested_span_count += 1

        enriched_results = 0
        with self.db.session() as s:
            for trace_id, b in grouped.items():
                min_ns = b["min_ns"]
                normalized_spans: list[SpanRecord] = []
                total_p_tok = 0
                total_c_tok = 0
                total_tok = 0
                detected_model = ""
                has_err = False
                root_name = ""
                merged_attrs = dict(b["resource_attributes"])

                for sp in b["spans"]:
                    s_ms = (
                        round((sp["raw_start_ns"] - min_ns) / 1_000_000.0, 2)
                        if (sp["raw_start_ns"] is not None and min_ns is not None)
                        else sp["start_ms"]
                    )
                    attrs = sp["attributes"]
                    merged_attrs.update(attrs)
                    if sp["status"] == "error":
                        has_err = True
                    if not root_name and not sp["parent_id"]:
                        root_name = sp["name"]
                    if attrs.get("gen_ai.request.model") and not detected_model:
                        detected_model = str(attrs["gen_ai.request.model"])
                    total_p_tok += int(attrs.get("gen_ai.usage.input_tokens") or attrs.get("llm.usage.prompt_tokens") or 0)
                    total_c_tok += int(attrs.get("gen_ai.usage.output_tokens") or attrs.get("llm.usage.completion_tokens") or 0)
                    total_tok += int(attrs.get("gen_ai.usage.total_tokens") or 0)

                    normalized_spans.append(
                        SpanRecord(
                            span_id=sp["span_id"],
                            parent_id=sp["parent_id"],
                            name=sp["name"],
                            kind=sp["kind"],
                            start_ms=max(0.0, s_ms),
                            duration_ms=max(0.0, sp["duration_ms"]),
                            status=sp["status"],
                            attributes=attrs,
                        )
                    )

                if not root_name and normalized_spans:
                    root_name = normalized_spans[0].name
                final_tokens = total_tok or (total_p_tok + total_c_tok)
                total_dur = max((sp.start_ms + sp.duration_ms for sp in normalized_spans), default=0.0)
                est_cost = estimate_cost_usd(
                    model=detected_model,
                    prompt_tokens=total_p_tok,
                    completion_tokens=total_c_tok,
                    total_tokens=final_tokens,
                )

                run_id = str(merged_attrs.get("eval.run_id") or "").strip() or None
                case_id = str(merged_attrs.get("eval.case_id") or "").strip() or None
                agent_id = str(merged_attrs.get("eval.agent_id") or "").strip() or None
                session_id = str(merged_attrs.get("session.id") or merged_attrs.get("langfuse.session.id") or "").strip() or None
                user_id = str(merged_attrs.get("enduser.id") or merged_attrs.get("user.id") or "").strip() or None

                existing = s.get(IngestedTraceRow, trace_id)
                span_dicts = [sp.model_dump() for sp in normalized_spans]
                if existing is None:
                    s.add(
                        IngestedTraceRow(
                            trace_id=trace_id,
                            service_name=b["service_name"],
                            agent_id=agent_id,
                            run_id=run_id,
                            case_id=case_id,
                            session_id=session_id,
                            user_id=user_id,
                            root_span_name=root_name,
                            status="error" if has_err else "ok",
                            total_duration_ms=round(total_dur, 2),
                            total_tokens=final_tokens,
                            estimated_cost_usd=est_cost,
                            spans=span_dicts,
                            resource_attributes=b["resource_attributes"],
                            created_at=_utc_now(),
                        )
                    )
                else:
                    merged_by_id = {x["span_id"]: x for x in (existing.spans or [])}
                    for sd in span_dicts:
                        merged_by_id[sd["span_id"]] = sd
                    existing.spans = list(merged_by_id.values())
                    existing.total_duration_ms = max(existing.total_duration_ms, round(total_dur, 2))
                    existing.total_tokens = max(existing.total_tokens, final_tokens)
                    existing.estimated_cost_usd = max(existing.estimated_cost_usd, est_cost)
                    if has_err:
                        existing.status = "error"

                # Auto-enrich matching EvalResultRow with real nested OTLP spans
                if run_id and case_id:
                    res_row = s.scalar(
                        select(EvalResultRow).where(
                            EvalResultRow.run_id == run_id,
                            EvalResultRow.case_id == case_id,
                        )
                    )
                    if res_row is not None:
                        res_row.spans = span_dicts
                        enriched_results += 1

            s.commit()

        return {
            "accepted": True,
            "traces_ingested": len(grouped),
            "spans_ingested": ingested_span_count,
            "eval_results_enriched": enriched_results,
            "trace_ids": list(grouped.keys()),
        }

    def get_ingested_trace(self, trace_id: str) -> IngestedTraceInfo | None:
        with self.db.session() as s:
            r = s.get(IngestedTraceRow, trace_id)
            if r is None:
                return None
            return self._to_ingested_trace(r)

    def update_ingested_trace_eval(self, trace_id: str, scores: list[ScoreItem], passed: bool) -> None:
        with self.db.session() as s:
            r = s.get(IngestedTraceRow, trace_id)
            if r is None:
                return
            r.online_scores = [sc.model_dump() for sc in scores]
            r.online_passed = bool(passed)
            s.commit()

    def enqueue_online_trace_for_review(
        self,
        trace: IngestedTraceInfo,
        *,
        prompt: str,
        answer: str,
        scores: list[ScoreItem],
        diagnosis: str,
    ) -> str:
        """Push a low-scoring production OTLP trace directly into the Human Review Queue."""
        with self.db.session() as s:
            agent_id = trace.agent_id
            if not agent_id or s.get(AgentTargetRow, agent_id) is None:
                first_agent = s.scalars(select(AgentTargetRow.id).limit(1)).first()
                agent_id = first_agent or "online-prod"
                if s.get(AgentTargetRow, agent_id) is None:
                    s.add(
                        AgentTargetRow(
                            id=agent_id,
                            name="Production Online Traffic",
                            short_name="线上流量",
                            avatar="ON",
                            protocol="http_generic",
                            endpoint="otlp://ingested",
                            description="Auto-created target for online OTLP evaluation.",
                            config={},
                            status="online",
                            created_at=_utc_now(),
                        )
                    )
                    s.flush()

            online_run_id = f"online-{agent_id}"
            run_row = s.get(EvalRunRow, online_run_id)
            if run_row is None:
                run_row = EvalRunRow(
                    id=online_run_id,
                    seq=0,
                    agent_id=agent_id,
                    dataset_ids=["online-otlp"],
                    status="completed",
                    progress=100.0,
                    current_step="Online Production Monitoring",
                    repeat_k=1,
                    grader_mode="hybrid",
                    judge_template_ids=[],
                    label="线上自动评测",
                    summary=RunSummary().model_dump(),
                    created_at=_utc_now(),
                    finished_at=_utc_now(),
                )
                s.add(run_row)
                s.flush()

            res_id = f"onl-{trace.trace_id[:16]}"
            existing = s.get(EvalResultRow, res_id)
            if existing is None:
                s.add(
                    EvalResultRow(
                        id=res_id,
                        run_id=online_run_id,
                        dataset_id=f"otlp:{trace.service_name}",
                        case_id=trace.case_id or f"OTLP-{trace.trace_id[:8]}",
                        case_title=f"[线上告警] {trace.root_span_name or trace.service_name}",
                        dimension="线上评测",
                        passed=False,
                        hard_gate_passed=False,
                        pass_at_k=0.0,
                        pass_pow_k=0.0,
                        latency_ms=trace.total_duration_ms,
                        steps=max(1, len(trace.spans)),
                        total_tokens=trace.total_tokens,
                        estimated_cost_usd=trace.estimated_cost_usd,
                        failure_category="online_eval_fail",
                        diagnosis=diagnosis,
                        prompt=prompt,
                        answer_preview=answer[:600],
                        full_answer=answer,
                        scores=[sc.model_dump() for sc in scores],
                        spans=[sp.model_dump() for sp in trace.spans],
                    )
                )
            else:
                existing.diagnosis = diagnosis
                existing.scores = [sc.model_dump() for sc in scores]
            s.commit()
            return res_id

    def list_ingested_traces(
        self,
        *,
        service_name: str | None = None,
        session_id: str | None = None,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[IngestedTraceInfo]:
        with self.db.session() as s:
            stmt = select(IngestedTraceRow).order_by(IngestedTraceRow.created_at.desc()).limit(limit)
            if service_name:
                stmt = stmt.where(IngestedTraceRow.service_name == service_name)
            if session_id:
                stmt = stmt.where(IngestedTraceRow.session_id == session_id)
            if run_id:
                stmt = stmt.where(IngestedTraceRow.run_id == run_id)
            rows = s.scalars(stmt).all()
            return [self._to_ingested_trace(r) for r in rows]

    # ------------------------- Online Eval Rules -------------------------
    def list_online_rules(self) -> list[OnlineEvalRuleInfo]:
        with self.db.session() as s:
            rows = s.scalars(select(OnlineEvalRuleRow).order_by(OnlineEvalRuleRow.created_at.desc())).all()
            return [self._to_online_rule(r) for r in rows]

    def create_online_rule(self, payload: OnlineEvalRuleCreate) -> OnlineEvalRuleInfo:
        now = _utc_now()
        with self.db.session() as s:
            row = OnlineEvalRuleRow(
                id=_short_id("rule"),
                name=payload.name.strip(),
                service_name=(payload.service_name or "*").strip(),
                sample_rate=float(payload.sample_rate),
                judge_template_id=payload.judge_template_id.strip(),
                auto_enqueue_on_fail=bool(payload.auto_enqueue_on_fail),
                webhook_url=payload.webhook_url.strip(),
                enabled=bool(payload.enabled),
                created_at=now,
                updated_at=now,
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return self._to_online_rule(row)

    def update_online_rule(self, rule_id: str, payload: OnlineEvalRuleUpdate) -> OnlineEvalRuleInfo | None:
        with self.db.session() as s:
            row = s.get(OnlineEvalRuleRow, rule_id)
            if row is None:
                return None
            if payload.name is not None:
                row.name = payload.name.strip()
            if payload.service_name is not None:
                row.service_name = payload.service_name.strip() or "*"
            if payload.sample_rate is not None:
                row.sample_rate = float(payload.sample_rate)
            if payload.judge_template_id is not None:
                row.judge_template_id = payload.judge_template_id.strip()
            if payload.auto_enqueue_on_fail is not None:
                row.auto_enqueue_on_fail = bool(payload.auto_enqueue_on_fail)
            if payload.webhook_url is not None:
                row.webhook_url = payload.webhook_url.strip()
            if payload.enabled is not None:
                row.enabled = bool(payload.enabled)
            row.updated_at = _utc_now()
            s.commit()
            s.refresh(row)
            return self._to_online_rule(row)

    def delete_online_rule(self, rule_id: str) -> bool:
        with self.db.session() as s:
            row = s.get(OnlineEvalRuleRow, rule_id)
            if row is None:
                return False
            s.delete(row)
            s.commit()
            return True

    # ------------------------- Scheduled Regressions -------------------------
    def list_schedules(self) -> list[EvalScheduleInfo]:
        with self.db.session() as s:
            rows = s.scalars(select(EvalScheduleRow).order_by(EvalScheduleRow.created_at.desc())).all()
            return [self._to_schedule(r) for r in rows]

    def get_schedule(self, schedule_id: str) -> EvalScheduleInfo | None:
        with self.db.session() as s:
            r = s.get(EvalScheduleRow, schedule_id)
            return self._to_schedule(r) if r else None

    def create_schedule(self, payload: EvalScheduleCreate) -> EvalScheduleInfo:
        with self.db.session() as s:
            row = EvalScheduleRow(
                id=_short_id("sched"),
                name=payload.name.strip(),
                agent_id=payload.agent_id,
                dataset_ids=list(payload.dataset_ids),
                interval_minutes=int(payload.interval_minutes),
                repeat_k=int(payload.repeat_k),
                grader_mode=payload.grader_mode,
                judge_template_ids=list(payload.judge_template_ids),
                webhook_url=payload.webhook_url.strip(),
                alert_on_fail_only=bool(payload.alert_on_fail_only),
                enabled=bool(payload.enabled),
                created_at=_utc_now(),
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return self._to_schedule(row)

    def update_schedule(self, schedule_id: str, payload: EvalScheduleUpdate) -> EvalScheduleInfo | None:
        with self.db.session() as s:
            row = s.get(EvalScheduleRow, schedule_id)
            if row is None:
                return None
            if payload.name is not None:
                row.name = payload.name.strip()
            if payload.dataset_ids is not None:
                row.dataset_ids = list(payload.dataset_ids)
            if payload.interval_minutes is not None:
                row.interval_minutes = int(payload.interval_minutes)
            if payload.repeat_k is not None:
                row.repeat_k = int(payload.repeat_k)
            if payload.grader_mode is not None:
                row.grader_mode = payload.grader_mode
            if payload.judge_template_ids is not None:
                row.judge_template_ids = list(payload.judge_template_ids)
            if payload.webhook_url is not None:
                row.webhook_url = payload.webhook_url.strip()
            if payload.alert_on_fail_only is not None:
                row.alert_on_fail_only = bool(payload.alert_on_fail_only)
            if payload.enabled is not None:
                row.enabled = bool(payload.enabled)
            s.commit()
            s.refresh(row)
            return self._to_schedule(row)

    def delete_schedule(self, schedule_id: str) -> bool:
        with self.db.session() as s:
            row = s.get(EvalScheduleRow, schedule_id)
            if row is None:
                return False
            s.delete(row)
            s.commit()
            return True

    def mark_schedule_executed(self, schedule_id: str, run_id: str, status: str) -> None:
        with self.db.session() as s:
            row = s.get(EvalScheduleRow, schedule_id)
            if row is None:
                return
            row.last_run_at = _utc_now()
            row.last_run_id = run_id
            row.last_status = status
            s.commit()

    def claim_due_schedules(self) -> list[str]:
        """Multi-replica safe schedule claiming using FOR UPDATE SKIP LOCKED on PostgreSQL."""
        now = _utc_now()
        claimed: list[str] = []
        with self.db.session() as s:
            stmt = select(EvalScheduleRow).where(EvalScheduleRow.enabled.is_(True))
            if self.db.dialect_name == "postgresql":
                stmt = stmt.with_for_update(skip_locked=True)
            rows = s.scalars(stmt).all()
            for r in rows:
                due = r.last_run_at is None or (now - r.last_run_at) >= timedelta(minutes=max(1, int(r.interval_minutes)))
                if due:
                    r.last_run_at = now
                    r.last_status = "running"
                    claimed.append(r.id)
            if claimed:
                s.commit()
        return claimed

    @staticmethod
    def _to_ingested_trace(r: IngestedTraceRow) -> IngestedTraceInfo:
        return IngestedTraceInfo(
            trace_id=r.trace_id,
            service_name=r.service_name,
            agent_id=r.agent_id,
            run_id=r.run_id,
            case_id=r.case_id,
            session_id=r.session_id,
            user_id=r.user_id,
            root_span_name=r.root_span_name,
            status=r.status,
            total_duration_ms=float(r.total_duration_ms),
            total_tokens=int(r.total_tokens),
            estimated_cost_usd=float(r.estimated_cost_usd),
            online_passed=r.online_passed,
            online_scores=[ScoreItem(**sc) for sc in (r.online_scores or [])],
            spans=[SpanRecord(**sp) for sp in (r.spans or [])],
            resource_attributes=dict(r.resource_attributes or {}),
            created_at=r.created_at,
        )

    @staticmethod
    def _to_online_rule(r: OnlineEvalRuleRow) -> OnlineEvalRuleInfo:
        return OnlineEvalRuleInfo(
            id=r.id,
            name=r.name,
            service_name=r.service_name,
            sample_rate=float(r.sample_rate),
            judge_template_id=r.judge_template_id,
            auto_enqueue_on_fail=bool(r.auto_enqueue_on_fail),
            webhook_url=r.webhook_url,
            enabled=bool(r.enabled),
            created_at=r.created_at,
            updated_at=r.updated_at,
        )

    @staticmethod
    def _to_schedule(r: EvalScheduleRow) -> EvalScheduleInfo:
        return EvalScheduleInfo(
            id=r.id,
            name=r.name,
            agent_id=r.agent_id,
            dataset_ids=list(r.dataset_ids or []),
            interval_minutes=int(r.interval_minutes),
            repeat_k=int(r.repeat_k),
            grader_mode=r.grader_mode,
            judge_template_ids=list(r.judge_template_ids or []),
            webhook_url=r.webhook_url,
            alert_on_fail_only=bool(r.alert_on_fail_only),
            enabled=bool(r.enabled),
            last_run_at=r.last_run_at,
            last_run_id=r.last_run_id,
            last_status=r.last_status,
            created_at=r.created_at,
        )

    def compute_matrix(self, run_ids: list[str]) -> dict[str, Any]:
        """Compute multi-run (2-6 runs) side-by-side matrix across cases, latency, cost, and pass rates."""
        runs: list[EvalRunInfo] = []
        for rid in dict.fromkeys(run_ids):
            r = self.get_run(rid, include_results=True)
            if r is not None:
                runs.append(r)
        columns = [
            {
                "run_id": r.id,
                "agent_id": r.agent_id,
                "label": r.label,
                "pass_rate": r.summary.pass_rate,
                "hard_gates_all_pass": r.summary.hard_gates_all_pass,
                "p95_latency_ms": r.summary.p95_latency_ms,
                "total_cost_usd": r.summary.total_cost_usd,
                "total_cases": r.summary.total_cases,
            }
            for r in runs
        ]
        case_order: list[str] = []
        case_titles: dict[str, str] = {}
        run_case_maps: dict[str, dict[str, EvalResultRecord]] = {}
        for r in runs:
            cmap: dict[str, EvalResultRecord] = {}
            for res in r.results:
                cmap[res.case_id] = res
                if res.case_id not in case_titles:
                    case_order.append(res.case_id)
                    case_titles[res.case_id] = res.case_title
            run_case_maps[r.id] = cmap

        rows = []
        for cid in case_order:
            cells: dict[str, Any] = {}
            for r in runs:
                rec = run_case_maps[r.id].get(cid)
                cells[r.id] = (
                    {
                        "passed": rec.passed,
                        "latency_ms": rec.latency_ms,
                        "cost_usd": rec.estimated_cost_usd,
                        "diagnosis": rec.diagnosis,
                    }
                    if rec
                    else None
                )
            rows.append({"case_id": cid, "case_title": case_titles[cid], "cells": cells})
        return {"columns": columns, "rows": rows}

    def list_otlp_threads(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """Group ingested OTLP traces by session_id into chronological conversation threads."""
        traces = self.list_ingested_traces(limit=200)
        grouped: dict[str, list[IngestedTraceInfo]] = {}
        for t in traces:
            key = t.session_id or f"single:{t.trace_id}"
            grouped.setdefault(key, []).append(t)

        threads: list[dict[str, Any]] = []
        for sess_id, t_list in grouped.items():
            ordered = sorted(t_list, key=lambda x: x.created_at)
            threads.append(
                {
                    "session_id": sess_id,
                    "service_name": ordered[-1].service_name,
                    "trace_count": len(ordered),
                    "total_duration_ms": round(sum(x.total_duration_ms for x in ordered), 1),
                    "total_tokens": sum(x.total_tokens for x in ordered),
                    "total_cost_usd": round(sum(x.estimated_cost_usd for x in ordered), 6),
                    "error_count": sum(1 for x in ordered if x.status == "error" or x.online_passed is False),
                    "latest_at": ordered[-1].created_at.isoformat(),
                    "traces": [x.model_dump(mode="json") for x in ordered],
                }
            )
        threads.sort(key=lambda x: x["latest_at"], reverse=True)
        return threads[:limit]

    def get_otlp_analytics(self, *, days: int = 7) -> dict[str, Any]:
        """Aggregate production OTLP traces into KPI summary and daily trend series."""
        cutoff = _utc_now() - timedelta(days=max(1, min(30, days)))
        with self.db.session() as s:
            rows = s.scalars(
                select(IngestedTraceRow)
                .where(IngestedTraceRow.created_at >= cutoff)
                .order_by(IngestedTraceRow.created_at.asc())
            ).all()

        total = len(rows)
        errors = sum(1 for r in rows if r.status == "error")
        total_cost = round(sum(float(r.estimated_cost_usd or 0.0) for r in rows), 6)
        avg_lat = round(sum(float(r.total_duration_ms or 0.0) for r in rows) / total, 1) if total else 0.0
        online_eval_rows = [r for r in rows if r.online_passed is not None]
        online_pass_rate = (
            round(sum(1 for r in online_eval_rows if r.online_passed) / len(online_eval_rows) * 100.0, 1)
            if online_eval_rows
            else None
        )

        daily: dict[str, dict[str, Any]] = {}
        for r in rows:
            day_key = r.created_at.strftime("%m-%d")
            bucket = daily.setdefault(
                day_key,
                {"date": day_key, "traces": 0, "errors": 0, "cost_usd": 0.0, "lat_sum": 0.0},
            )
            bucket["traces"] += 1
            if r.status == "error" or r.online_passed is False:
                bucket["errors"] += 1
            bucket["cost_usd"] = round(bucket["cost_usd"] + float(r.estimated_cost_usd or 0.0), 6)
            bucket["lat_sum"] += float(r.total_duration_ms or 0.0)

        series = [
            {
                "date": v["date"],
                "traces": v["traces"],
                "errors": v["errors"],
                "cost_usd": v["cost_usd"],
                "avg_latency_ms": round(v["lat_sum"] / v["traces"], 1) if v["traces"] else 0.0,
            }
            for v in daily.values()
        ]
        return {
            "days": days,
            "total_traces": total,
            "error_count": errors,
            "error_rate": round((errors / total) * 100.0, 1) if total else 0.0,
            "avg_latency_ms": avg_lat,
            "total_cost_usd": total_cost,
            "online_eval_count": len(online_eval_rows),
            "online_pass_rate": online_pass_rate,
            "daily_series": series,
        }

    # ------------------------- Prompt Version Registry -------------------------
    def list_prompts(self, *, name: str | None = None) -> list[PromptTemplateInfo]:
        with self.db.session() as s:
            stmt = select(PromptTemplateRow).order_by(PromptTemplateRow.name.asc(), PromptTemplateRow.version.desc())
            if name:
                stmt = stmt.where(PromptTemplateRow.name == name)
            rows = s.scalars(stmt).all()
            return [
                PromptTemplateInfo(
                    id=r.id,
                    name=r.name,
                    version=int(r.version),
                    label=r.label,
                    system_prompt=r.system_prompt,
                    model=r.model,
                    temperature=float(r.temperature),
                    description=r.description,
                    created_at=r.created_at,
                )
                for r in rows
            ]

    def create_prompt(self, payload: PromptTemplateCreate) -> PromptTemplateInfo:
        clean_name = payload.name.strip()
        with self.db.session() as s:
            max_ver = s.scalar(select(func.max(PromptTemplateRow.version)).where(PromptTemplateRow.name == clean_name)) or 0
            next_ver = int(max_ver) + 1
            row = PromptTemplateRow(
                id=_short_id("prm"),
                name=clean_name,
                version=next_ver,
                label=payload.label,
                system_prompt=payload.system_prompt.strip(),
                model=payload.model.strip(),
                temperature=float(payload.temperature),
                description=payload.description.strip(),
                created_at=_utc_now(),
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return PromptTemplateInfo(
                id=row.id,
                name=row.name,
                version=int(row.version),
                label=row.label,
                system_prompt=row.system_prompt,
                model=row.model,
                temperature=float(row.temperature),
                description=row.description,
                created_at=row.created_at,
            )

    def delete_prompt(self, prompt_id: str) -> bool:
        with self.db.session() as s:
            row = s.get(PromptTemplateRow, prompt_id)
            if row is None:
                return False
            s.delete(row)
            s.commit()
            return True

