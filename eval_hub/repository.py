from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from .db import (
    AgentTargetRow,
    Database,
    DatasetBindingRow,
    DatasetRow,
    EvalCaseRow,
    EvalResultRow,
    EvalRunRow,
)
from .schemas import (
    AgentTarget,
    AgentTargetCreate,
    AgentTargetUpdate,
    DatasetCreate,
    DatasetInfo,
    EvalCase,
    EvalCaseInput,
    EvalResultRecord,
    EvalRunInfo,
    RunDiffItem,
    RunDiffResponse,
    RunSummary,
    ScoreItem,
    SpanRecord,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _short_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class EvalRepository:
    """PostgreSQL-backed CRUD & analytics repository for Agent Eval Hub."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------- Agents -------------------------
    def list_agents(self) -> list[AgentTarget]:
        with self.db.session() as s:
            rows = s.scalars(select(AgentTargetRow).order_by(AgentTargetRow.created_at.asc())).all()
            return [self._to_agent(r) for r in rows]

    def get_agent(self, agent_id: str) -> AgentTarget | None:
        with self.db.session() as s:
            row = s.get(AgentTargetRow, agent_id)
            return self._to_agent(row) if row else None

    def create_agent(self, payload: AgentTargetCreate) -> AgentTarget:
        agent_id = (payload.id or _short_id("agent")).strip()
        short_name = (payload.short_name or payload.name[:16]).strip()
        avatar = (payload.avatar or payload.name[:2].upper()).strip()[:4]
        with self.db.session() as s:
            row = s.get(AgentTargetRow, agent_id)
            if row is None:
                row = AgentTargetRow(
                    id=agent_id,
                    name=payload.name.strip(),
                    short_name=short_name,
                    avatar=avatar,
                    protocol=payload.protocol,
                    endpoint=payload.endpoint.strip(),
                    description=payload.description.strip(),
                    config=dict(payload.config),
                    status="online",
                    created_at=_utc_now(),
                )
                s.add(row)
            else:
                row.name = payload.name.strip()
                row.short_name = short_name
                row.avatar = avatar
                row.protocol = payload.protocol
                row.endpoint = payload.endpoint.strip()
                row.description = payload.description.strip()
                row.config = dict(payload.config)
            s.flush()

            for ds_id in payload.default_dataset_ids:
                if s.get(DatasetRow, ds_id) is not None:
                    exists = s.scalar(
                        select(DatasetBindingRow).where(
                            DatasetBindingRow.dataset_id == ds_id,
                            DatasetBindingRow.agent_id == agent_id,
                        )
                    )
                    if exists is None:
                        s.add(DatasetBindingRow(dataset_id=ds_id, agent_id=agent_id))
            s.commit()
            s.refresh(row)
            return self._to_agent(row)

    def update_agent(self, agent_id: str, payload: AgentTargetUpdate) -> AgentTarget | None:
        with self.db.session() as s:
            row = s.get(AgentTargetRow, agent_id)
            if row is None:
                return None
            if payload.name is not None:
                row.name = payload.name.strip()
                if payload.short_name is None:
                    row.short_name = row.name[:16]
            if payload.short_name is not None:
                row.short_name = payload.short_name.strip()
            if payload.avatar is not None:
                row.avatar = payload.avatar.strip()[:4]
            if payload.protocol is not None:
                row.protocol = payload.protocol
            if payload.endpoint is not None:
                row.endpoint = payload.endpoint.strip()
            if payload.description is not None:
                row.description = payload.description.strip()
            if payload.config is not None:
                merged = dict(row.config or {})
                incoming = dict(payload.config)
                # Preserve existing secret fields when caller leaves them blank during edit
                for secret_key in ("api_key", "login_password"):
                    if secret_key in incoming and not str(incoming[secret_key] or "").strip():
                        if incoming.get("auth_type") == "none":
                            merged.pop(secret_key, None)
                        incoming.pop(secret_key, None)
                merged.update(incoming)
                if merged.get("auth_type") == "none":
                    merged.pop("api_key", None)
                    merged.pop("login_password", None)
                row.config = merged

            if payload.dataset_ids is not None:
                existing_rows = s.scalars(
                    select(DatasetBindingRow).where(DatasetBindingRow.agent_id == agent_id)
                ).all()
                for b in existing_rows:
                    s.delete(b)
                s.flush()
                for ds_id in dict.fromkeys(payload.dataset_ids):
                    if s.get(DatasetRow, ds_id) is not None:
                        s.add(DatasetBindingRow(dataset_id=ds_id, agent_id=agent_id))

            s.commit()
            s.refresh(row)
            return self._to_agent(row)

    def delete_agent(self, agent_id: str) -> bool:
        with self.db.session() as s:
            row = s.get(AgentTargetRow, agent_id)
            if row is None:
                return False
            s.delete(row)
            s.commit()
            return True

    # ------------------------- Datasets & Cases -------------------------
    def list_datasets(
        self,
        *,
        origin: str | None = None,
        agent_id: str | None = None,
        include_cases: bool = True,
    ) -> list[DatasetInfo]:
        with self.db.session() as s:
            stmt = select(DatasetRow).order_by(DatasetRow.origin.desc(), DatasetRow.created_at.desc())
            if origin in ("system", "custom"):
                stmt = stmt.where(DatasetRow.origin == origin)
            rows = s.scalars(stmt).all()

            bindings = s.scalars(select(DatasetBindingRow)).all()
            bound_map: dict[str, list[str]] = {}
            for b in bindings:
                bound_map.setdefault(b.dataset_id, []).append(b.agent_id)

            case_map: dict[str, list[EvalCase]] = {}
            all_cases = s.scalars(select(EvalCaseRow).order_by(EvalCaseRow.sort_order.asc(), EvalCaseRow.id.asc())).all()
            for c in all_cases:
                case_map.setdefault(c.dataset_id, []).append(self._to_case(c))

            out: list[DatasetInfo] = []
            for r in rows:
                bound_agents = bound_map.get(r.id, [])
                if agent_id and agent_id not in bound_agents:
                    continue
                cases = case_map.get(r.id, [])
                out.append(
                    DatasetInfo(
                        id=r.id,
                        name=r.name,
                        description=r.description,
                        origin=r.origin,
                        tags=list(r.tags or []),
                        bound_agent_ids=bound_agents,
                        case_count=len(cases),
                        version=r.version,
                        created_at=r.created_at,
                        updated_at=r.updated_at,
                        cases=cases if include_cases else [],
                    )
                )
            return out

    def get_dataset(self, dataset_id: str) -> DatasetInfo | None:
        with self.db.session() as s:
            r = s.get(DatasetRow, dataset_id)
            if r is None:
                return None
            bindings = s.scalars(select(DatasetBindingRow.agent_id).where(DatasetBindingRow.dataset_id == r.id)).all()
            cases = s.scalars(
                select(EvalCaseRow)
                .where(EvalCaseRow.dataset_id == r.id)
                .order_by(EvalCaseRow.sort_order.asc(), EvalCaseRow.id.asc())
            ).all()
            return DatasetInfo(
                id=r.id,
                name=r.name,
                description=r.description,
                origin=r.origin,
                tags=list(r.tags or []),
                bound_agent_ids=list(bindings),
                case_count=len(cases),
                version=r.version,
                created_at=r.created_at,
                updated_at=r.updated_at,
                cases=[self._to_case(c) for c in cases],
            )

    def create_dataset(self, payload: DatasetCreate) -> DatasetInfo:
        ds_id = (payload.id or _short_id("custom" if payload.origin == "custom" else "sys")).strip()
        now = _utc_now()
        with self.db.session() as s:
            row = s.get(DatasetRow, ds_id)
            if row is None:
                row = DatasetRow(
                    id=ds_id,
                    name=payload.name.strip(),
                    description=payload.description.strip(),
                    origin=payload.origin,
                    tags=list(payload.tags),
                    version="v1.0",
                    created_at=now,
                    updated_at=now,
                )
                s.add(row)
            else:
                row.name = payload.name.strip()
                row.description = payload.description.strip()
                row.tags = list(payload.tags)
                row.updated_at = now
            s.flush()

            for idx, c in enumerate(payload.cases):
                cid = (c.id or f"{ds_id[:4].upper()}-{idx + 1:02d}").strip()
                # Ensure global PK uniqueness across datasets
                pk_id = cid if cid.startswith(ds_id + ":") else f"{ds_id}:{cid}"
                if s.get(EvalCaseRow, pk_id) is None:
                    s.add(
                        EvalCaseRow(
                            id=pk_id,
                            dataset_id=ds_id,
                            title=c.title.strip() or c.prompt[:42],
                            dimension=c.dimension or "general",
                            actor=c.actor or "user",
                            prompt=c.prompt.strip(),
                            expected_summary=c.expected_summary.strip(),
                            gate_label=c.gate_label or "Anchor Match",
                            hard_gate=bool(c.hard_gate),
                            assertions=dict(c.assertions),
                            extra_metadata=dict(c.metadata),
                            sort_order=idx,
                        )
                    )

            for aid in payload.bound_agent_ids:
                if s.get(AgentTargetRow, aid) is not None:
                    exists = s.scalar(
                        select(DatasetBindingRow).where(
                            DatasetBindingRow.dataset_id == ds_id,
                            DatasetBindingRow.agent_id == aid,
                        )
                    )
                    if exists is None:
                        s.add(DatasetBindingRow(dataset_id=ds_id, agent_id=aid))
            s.commit()
        ds = self.get_dataset(ds_id)
        assert ds is not None
        return ds

    def set_dataset_binding(self, dataset_id: str, agent_id: str, bound: bool = True) -> DatasetInfo | None:
        with self.db.session() as s:
            if s.get(DatasetRow, dataset_id) is None or s.get(AgentTargetRow, agent_id) is None:
                return None
            existing = s.scalar(
                select(DatasetBindingRow).where(
                    DatasetBindingRow.dataset_id == dataset_id,
                    DatasetBindingRow.agent_id == agent_id,
                )
            )
            if bound and existing is None:
                s.add(DatasetBindingRow(dataset_id=dataset_id, agent_id=agent_id))
            elif not bound and existing is not None:
                s.delete(existing)
            s.commit()
        return self.get_dataset(dataset_id)

    def clone_dataset(self, source_dataset_id: str, *, new_name: str, bind_agent_ids: list[str]) -> DatasetInfo | None:
        src = self.get_dataset(source_dataset_id)
        if src is None:
            return None
        cloned_cases = [
            EvalCaseInput(
                id=c.id.split(":", 1)[-1],
                title=c.title,
                dimension=c.dimension,
                actor=c.actor,
                prompt=c.prompt,
                expected_summary=c.expected_summary,
                gate_label=c.gate_label,
                hard_gate=c.hard_gate,
                assertions=dict(c.assertions),
                metadata=dict(c.metadata),
            )
            for c in src.cases
        ]
        return self.create_dataset(
            DatasetCreate(
                name=new_name or f"{src.name} (Copy)",
                description=src.description,
                origin="custom",
                tags=[*src.tags, "Cloned"],
                bound_agent_ids=bind_agent_ids,
                cases=cloned_cases,
            )
        )

    def delete_dataset(self, dataset_id: str) -> bool:
        with self.db.session() as s:
            row = s.get(DatasetRow, dataset_id)
            if row is None or row.origin == "system":
                return False
            s.delete(row)
            s.commit()
            return True

    def parse_import_cases(self, raw_text: str, filename: str = "") -> list[EvalCaseInput]:
        text = raw_text.strip()
        if not text:
            return []
        lower_name = filename.lower()
        if lower_name.endswith(".csv") or (not text.startswith("[") and not text.startswith("{") and "," in text.splitlines()[0]):
            reader = csv.DictReader(io.StringIO(text))
            cases: list[EvalCaseInput] = []
            for i, row in enumerate(reader, start=1):
                prompt = (row.get("prompt") or row.get("question") or "").strip()
                if not prompt:
                    continue
                anchors_raw = (row.get("expected_anchors") or row.get("anchors") or "").strip()
                anchors = [a.strip() for a in anchors_raw.split("|") if a.strip()] if anchors_raw else []
                assertions: dict[str, Any] = {}
                if anchors:
                    assertions["expected_anchors"] = anchors
                if row.get("max_latency_ms"):
                    try:
                        assertions["max_latency_ms"] = float(row["max_latency_ms"])
                    except ValueError:
                        pass
                cases.append(
                    EvalCaseInput(
                        id=(row.get("id") or f"C{i:02d}").strip(),
                        title=(row.get("title") or prompt[:40]).strip(),
                        dimension=(row.get("dimension") or "custom").strip(),
                        actor=(row.get("actor") or "user").strip(),
                        prompt=prompt,
                        expected_summary=(row.get("expected") or row.get("expected_summary") or anchors_raw or "Custom check").strip(),
                        gate_label=(row.get("gate") or row.get("gate_label") or "Custom Check").strip(),
                        hard_gate=str(row.get("hard_gate") or "").lower() in ("true", "1", "yes"),
                        assertions=assertions,
                    )
                )
            return cases

        # JSON array / object or JSONL
        raw_items: list[dict[str, Any]] = []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                raw_items = [x for x in parsed if isinstance(x, dict)]
            elif isinstance(parsed, dict):
                if isinstance(parsed.get("cases"), list):
                    raw_items = [x for x in parsed["cases"] if isinstance(x, dict)]
                else:
                    raw_items = [parsed]
        except json.JSONDecodeError:
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        raw_items.append(obj)
                except json.JSONDecodeError:
                    raw_items.append({"prompt": line})

        out: list[EvalCaseInput] = []
        for i, item in enumerate(raw_items, start=1):
            prompt = str(item.get("prompt") or item.get("question") or "").strip()
            if not prompt:
                continue
            assertions = dict(item.get("assertions") or {})
            if "expected_anchors" in item and "expected_anchors" not in assertions:
                assertions["expected_anchors"] = item["expected_anchors"]
            if "max_latency_ms" in item and "max_latency_ms" not in assertions:
                assertions["max_latency_ms"] = item["max_latency_ms"]
            out.append(
                EvalCaseInput(
                    id=str(item.get("id") or f"U{i:02d}"),
                    title=str(item.get("title") or prompt[:42]),
                    dimension=str(item.get("dimension") or item.get("scope") or "custom"),
                    actor=str(item.get("actor") or "user"),
                    prompt=prompt,
                    expected_summary=str(item.get("expected_summary") or item.get("expected") or "Imported rule"),
                    gate_label=str(item.get("gate_label") or item.get("gate") or "Anchor Match"),
                    hard_gate=bool(item.get("hard_gate", False)),
                    assertions=assertions,
                )
            )
        return out

    # ------------------------- Runs & Results -------------------------
    def next_run_seq(self, agent_id: str) -> int:
        with self.db.session() as s:
            val = s.scalar(select(func.max(EvalRunRow.seq)).where(EvalRunRow.agent_id == agent_id))
            return int(val or 0) + 1

    def create_run(
        self,
        *,
        agent_id: str,
        dataset_ids: list[str],
        repeat_k: int = 1,
        grader_mode: str = "rules",
        baseline_run_id: str | None = None,
        label: str = "",
        status: str = "queued",
    ) -> EvalRunInfo:
        run_id = _short_id("run")
        seq = self.next_run_seq(agent_id)
        with self.db.session() as s:
            if baseline_run_id is None:
                prev = s.scalar(
                    select(EvalRunRow.id)
                    .where(EvalRunRow.agent_id == agent_id, EvalRunRow.status == "completed")
                    .order_by(EvalRunRow.seq.desc())
                    .limit(1)
                )
                baseline_run_id = prev
            row = EvalRunRow(
                id=run_id,
                seq=seq,
                agent_id=agent_id,
                dataset_ids=list(dataset_ids),
                status=status,
                progress=0.0,
                current_step="Queued",
                repeat_k=repeat_k,
                grader_mode=grader_mode,
                baseline_run_id=baseline_run_id,
                label=label or f"Run #{seq:02d}",
                summary=RunSummary().model_dump(),
                created_at=_utc_now(),
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return self._to_run(row, [])

    def update_run_progress(
        self,
        run_id: str,
        *,
        status: str | None = None,
        progress: float | None = None,
        current_step: str | None = None,
        summary: RunSummary | None = None,
        finished: bool = False,
    ) -> None:
        with self.db.session() as s:
            row = s.get(EvalRunRow, run_id)
            if row is None:
                return
            if status is not None:
                row.status = status
            if progress is not None:
                row.progress = round(float(progress), 1)
            if current_step is not None:
                row.current_step = current_step[:240]
            if summary is not None:
                row.summary = summary.model_dump()
            if finished:
                row.finished_at = _utc_now()
            s.commit()

    def add_result(self, result: EvalResultRecord) -> None:
        with self.db.session() as s:
            s.add(
                EvalResultRow(
                    id=result.id,
                    run_id=result.run_id,
                    dataset_id=result.dataset_id,
                    case_id=result.case_id,
                    case_title=result.case_title,
                    dimension=result.dimension,
                    passed=result.passed,
                    hard_gate_passed=result.hard_gate_passed,
                    pass_at_k=result.pass_at_k,
                    pass_pow_k=result.pass_pow_k,
                    latency_ms=result.latency_ms,
                    ttft_ms=result.ttft_ms,
                    steps=result.steps,
                    total_tokens=result.total_tokens,
                    failure_category=result.failure_category,
                    diagnosis=result.diagnosis,
                    answer_preview=result.answer_preview[:1000],
                    scores=[sc.model_dump() for sc in result.scores],
                    spans=[sp.model_dump() for sp in result.spans],
                )
            )
            s.commit()

    def list_runs(self, *, agent_id: str | None = None, limit: int = 20) -> list[EvalRunInfo]:
        with self.db.session() as s:
            stmt = select(EvalRunRow).order_by(EvalRunRow.created_at.desc(), EvalRunRow.seq.desc()).limit(limit)
            if agent_id:
                stmt = stmt.where(EvalRunRow.agent_id == agent_id)
            rows = s.scalars(stmt).all()
            return [self._to_run(r, []) for r in rows]

    def get_run(self, run_id: str, *, include_results: bool = True) -> EvalRunInfo | None:
        with self.db.session() as s:
            row = s.get(EvalRunRow, run_id)
            if row is None:
                return None
            results: list[EvalResultRecord] = []
            if include_results:
                res_rows = s.scalars(select(EvalResultRow).where(EvalResultRow.run_id == run_id)).all()
                results = [self._to_result(r) for r in res_rows]
            return self._to_run(row, results)

    def compute_diff(self, baseline_run_id: str, current_run_id: str) -> RunDiffResponse | None:
        base = self.get_run(baseline_run_id, include_results=True)
        cur = self.get_run(current_run_id, include_results=True)
        if base is None or cur is None:
            return None

        base_map = {r.case_id: r for r in base.results}
        items: list[RunDiffItem] = []
        fixed = 0
        regressed = 0
        for r in cur.results:
            b = base_map.get(r.case_id)
            if b is None:
                delta = "new"
                lat_d = 0.0
                tok_d = 0
                base_ok = None
            else:
                base_ok = b.passed
                lat_d = round(r.latency_ms - b.latency_ms, 1)
                tok_d = r.total_tokens - b.total_tokens
                if (not b.passed) and r.passed:
                    delta = "fixed"
                    fixed += 1
                elif b.passed and (not r.passed):
                    delta = "regression"
                    regressed += 1
                elif r.passed:
                    delta = "stable_pass"
                else:
                    delta = "still_fail"
            items.append(
                RunDiffItem(
                    case_id=r.case_id,
                    case_title=r.case_title,
                    dataset_id=r.dataset_id,
                    baseline_passed=base_ok,
                    current_passed=r.passed,
                    delta=delta,
                    latency_delta_ms=lat_d,
                    tokens_delta=tok_d,
                )
            )
        return RunDiffResponse(
            baseline_run_id=baseline_run_id,
            current_run_id=current_run_id,
            pass_rate_delta=round(cur.summary.pass_rate - base.summary.pass_rate, 1),
            avg_latency_delta_ms=round(cur.summary.avg_latency_ms - base.summary.avg_latency_ms, 1),
            fixed_count=fixed,
            regression_count=regressed,
            items=items,
        )

    def export_run_otel(self, run_id: str) -> dict[str, Any] | None:
        run = self.get_run(run_id, include_results=True)
        if run is None:
            return None
        resource_spans: list[dict[str, Any]] = []
        for res in run.results:
            spans = [
                {
                    "traceId": f"{run.id}-{res.case_id}",
                    "spanId": sp.span_id,
                    "parentSpanId": sp.parent_id or "",
                    "name": sp.name,
                    "kind": sp.kind,
                    "startTimeMs": sp.start_ms,
                    "durationMs": sp.duration_ms,
                    "status": {"code": "OK" if sp.status == "ok" else "ERROR"},
                    "attributes": sp.attributes,
                }
                for sp in res.spans
            ]
            resource_spans.append(
                {
                    "resource": {
                        "attributes": {
                            "service.name": "agent-eval-hub",
                            "eval.run_id": run.id,
                            "eval.agent_id": run.agent_id,
                            "eval.case_id": res.case_id,
                            "eval.passed": res.passed,
                        }
                    },
                    "scopeSpans": [{"scope": {"name": "eval_hub.runner"}, "spans": spans}],
                }
            )
        return {"resourceSpans": resource_spans}

    # ------------------------- Row Mappers -------------------------
    @staticmethod
    def _to_agent(r: AgentTargetRow) -> AgentTarget:
        return AgentTarget(
            id=r.id,
            name=r.name,
            short_name=r.short_name,
            avatar=r.avatar,
            protocol=r.protocol,
            endpoint=r.endpoint,
            description=r.description,
            config=dict(r.config or {}),
            status=r.status,
            created_at=r.created_at,
        )

    @staticmethod
    def _to_case(c: EvalCaseRow) -> EvalCase:
        return EvalCase(
            id=c.id.split(":", 1)[-1],
            dataset_id=c.dataset_id,
            title=c.title,
            dimension=c.dimension,
            actor=c.actor,
            prompt=c.prompt,
            expected_summary=c.expected_summary,
            gate_label=c.gate_label,
            hard_gate=bool(c.hard_gate),
            assertions=dict(c.assertions or {}),
            metadata=dict(c.extra_metadata or {}),
        )

    @staticmethod
    def _to_result(r: EvalResultRow) -> EvalResultRecord:
        return EvalResultRecord(
            id=r.id,
            run_id=r.run_id,
            dataset_id=r.dataset_id,
            case_id=r.case_id,
            case_title=r.case_title,
            dimension=r.dimension,
            passed=bool(r.passed),
            hard_gate_passed=bool(r.hard_gate_passed),
            pass_at_k=float(r.pass_at_k),
            pass_pow_k=float(r.pass_pow_k),
            latency_ms=float(r.latency_ms),
            ttft_ms=r.ttft_ms,
            steps=int(r.steps),
            total_tokens=int(r.total_tokens),
            failure_category=r.failure_category,
            diagnosis=r.diagnosis,
            answer_preview=r.answer_preview,
            scores=[ScoreItem(**s) for s in (r.scores or [])],
            spans=[SpanRecord(**sp) for sp in (r.spans or [])],
        )

    @staticmethod
    def _to_run(r: EvalRunRow, results: list[EvalResultRecord]) -> EvalRunInfo:
        return EvalRunInfo(
            id=r.id,
            seq=int(r.seq),
            agent_id=r.agent_id,
            dataset_ids=list(r.dataset_ids or []),
            status=r.status,
            progress=float(r.progress),
            current_step=r.current_step,
            repeat_k=int(r.repeat_k),
            grader_mode=r.grader_mode,
            baseline_run_id=r.baseline_run_id,
            label=r.label,
            summary=RunSummary(**(r.summary or {})),
            created_at=r.created_at,
            finished_at=r.finished_at,
            results=results,
        )
