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


class DatasetsRepoMixin:
    # ------------------------- Datasets & Cases -------------------------
    def list_datasets(
        self,
        *,
        origin: str | None = None,
        agent_id: str | None = None,
        project_id: str | None = None,
        include_cases: bool = True,
    ) -> list[DatasetInfo]:
        with self.db.session() as s:
            stmt = select(DatasetRow).order_by(DatasetRow.origin.desc(), DatasetRow.created_at.desc())
            if origin in ("system", "custom"):
                stmt = stmt.where(DatasetRow.origin == origin)
            if project_id:
                stmt = stmt.where((DatasetRow.origin == "system") | (DatasetRow.project_id == project_id))
            rows = s.scalars(stmt).all()

            bindings = s.scalars(select(DatasetBindingRow)).all()
            bound_map: dict[str, list[str]] = {}
            for b in bindings:
                bound_map.setdefault(b.dataset_id, []).append(b.agent_id)

            case_map: dict[str, list[EvalCase]] = {}
            case_counts: dict[str, int] = {}
            if include_cases:
                all_cases = s.scalars(select(EvalCaseRow).order_by(EvalCaseRow.sort_order.asc(), EvalCaseRow.id.asc())).all()
                for c in all_cases:
                    case_map.setdefault(c.dataset_id, []).append(self._to_case(c))
            else:
                count_rows = s.execute(
                    select(EvalCaseRow.dataset_id, func.count(EvalCaseRow.id)).group_by(EvalCaseRow.dataset_id)
                ).all()
                for ds_id, cnt in count_rows:
                    case_counts[str(ds_id)] = int(cnt)

            out: list[DatasetInfo] = []
            for r in rows:
                bound_agents = bound_map.get(r.id, [])
                if agent_id and agent_id not in bound_agents:
                    continue
                cases = case_map.get(r.id, []) if include_cases else []
                case_count = len(cases) if include_cases else case_counts.get(r.id, 0)
                out.append(
                    DatasetInfo(
                        id=r.id,
                        name=r.name,
                        description=r.description,
                        origin=r.origin,
                        tags=list(r.tags or []),
                        bound_agent_ids=bound_agents,
                        case_count=case_count,
                        version=r.version,
                        created_at=r.created_at,
                        updated_at=r.updated_at,
                        cases=cases,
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

    def create_dataset(self, payload: DatasetCreate, *, project_id: str = "default") -> DatasetInfo:
        ds_id = (payload.id or _short_id("custom" if payload.origin == "custom" else "sys")).strip()
        now = _utc_now()
        with self.db.session() as s:
            row = s.get(DatasetRow, ds_id)
            if row is None:
                row = DatasetRow(
                    id=ds_id,
                    project_id=project_id or "default",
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
                            turns=list(c.turns or []),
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
                turns=list(c.turns or []),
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

    @staticmethod
    def _bump_version(ver: str) -> str:
        raw = (ver or "v1.0").strip().lstrip("vV")
        parts = raw.split(".")
        try:
            major = int(parts[0])
            minor = int(parts[1]) if len(parts) > 1 else 0
            return f"v{major}.{minor + 1}"
        except ValueError:
            return "v1.1"

    def _save_dataset_snapshot(self, s, ds_row: DatasetRow) -> None:
        cases = s.scalars(
            select(EvalCaseRow)
            .where(EvalCaseRow.dataset_id == ds_row.id)
            .order_by(EvalCaseRow.sort_order.asc(), EvalCaseRow.id.asc())
        ).all()
        s.add(
            DatasetSnapshotRow(
                id=_short_id("snap"),
                dataset_id=ds_row.id,
                version=ds_row.version,
                case_count=len(cases),
                cases_snapshot=[self._to_case(c).model_dump(mode="json") for c in cases],
                created_at=_utc_now(),
            )
        )

    def list_dataset_snapshots(self, dataset_id: str) -> list[dict[str, Any]]:
        with self.db.session() as s:
            rows = s.scalars(
                select(DatasetSnapshotRow)
                .where(DatasetSnapshotRow.dataset_id == dataset_id)
                .order_by(DatasetSnapshotRow.created_at.desc())
            ).all()
            return [
                {
                    "id": r.id,
                    "dataset_id": r.dataset_id,
                    "version": r.version,
                    "case_count": int(r.case_count),
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    def add_dataset_case(self, dataset_id: str, payload: EvalCaseInput) -> DatasetInfo | None:
        with self.db.session() as s:
            ds_row = s.get(DatasetRow, dataset_id)
            if ds_row is None or ds_row.origin == "system":
                return None
            existing_count = s.scalar(select(func.count(EvalCaseRow.id)).where(EvalCaseRow.dataset_id == dataset_id)) or 0
            cid = (payload.id or f"C{int(existing_count) + 1:02d}").strip()
            pk_id = cid if cid.startswith(dataset_id + ":") else f"{dataset_id}:{cid}"
            if s.get(EvalCaseRow, pk_id) is not None:
                pk_id = f"{dataset_id}:{cid}-{uuid.uuid4().hex[:4]}"
            s.add(
                EvalCaseRow(
                    id=pk_id,
                    dataset_id=dataset_id,
                    title=payload.title.strip() or payload.prompt[:42],
                    dimension=payload.dimension or "custom",
                    actor=payload.actor or "user",
                    prompt=payload.prompt.strip(),
                    turns=list(payload.turns or []),
                    expected_summary=payload.expected_summary.strip(),
                    gate_label=payload.gate_label or "Anchor Match",
                    hard_gate=bool(payload.hard_gate),
                    assertions=dict(payload.assertions),
                    extra_metadata=dict(payload.metadata),
                    sort_order=int(existing_count),
                )
            )
            ds_row.version = self._bump_version(ds_row.version)
            ds_row.updated_at = _utc_now()
            s.flush()
            self._save_dataset_snapshot(s, ds_row)
            s.commit()
        return self.get_dataset(dataset_id)

    def update_dataset_case(self, dataset_id: str, case_id: str, payload: EvalCaseUpdate) -> DatasetInfo | None:
        with self.db.session() as s:
            ds_row = s.get(DatasetRow, dataset_id)
            if ds_row is None or ds_row.origin == "system":
                return None
            pk_id = case_id if case_id.startswith(dataset_id + ":") else f"{dataset_id}:{case_id}"
            row = s.get(EvalCaseRow, pk_id) or s.get(EvalCaseRow, case_id)
            if row is None or row.dataset_id != dataset_id:
                return None
            if payload.title is not None:
                row.title = payload.title.strip()
            if payload.dimension is not None:
                row.dimension = payload.dimension.strip()
            if payload.actor is not None:
                row.actor = payload.actor.strip()
            if payload.prompt is not None:
                row.prompt = payload.prompt.strip()
            if payload.turns is not None:
                row.turns = list(payload.turns)
            if payload.expected_summary is not None:
                row.expected_summary = payload.expected_summary.strip()
            if payload.gate_label is not None:
                row.gate_label = payload.gate_label.strip()
            if payload.hard_gate is not None:
                row.hard_gate = bool(payload.hard_gate)
            if payload.assertions is not None:
                row.assertions = dict(payload.assertions)
            ds_row.version = self._bump_version(ds_row.version)
            ds_row.updated_at = _utc_now()
            s.flush()
            self._save_dataset_snapshot(s, ds_row)
            s.commit()
        return self.get_dataset(dataset_id)

    def delete_dataset_case(self, dataset_id: str, case_id: str) -> DatasetInfo | None:
        with self.db.session() as s:
            ds_row = s.get(DatasetRow, dataset_id)
            if ds_row is None or ds_row.origin == "system":
                return None
            pk_id = case_id if case_id.startswith(dataset_id + ":") else f"{dataset_id}:{case_id}"
            row = s.get(EvalCaseRow, pk_id) or s.get(EvalCaseRow, case_id)
            if row is None or row.dataset_id != dataset_id:
                return None
            s.delete(row)
            ds_row.version = self._bump_version(ds_row.version)
            ds_row.updated_at = _utc_now()
            s.flush()
            self._save_dataset_snapshot(s, ds_row)
            s.commit()
        return self.get_dataset(dataset_id)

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
                    turns=list(item.get("turns") or []),
                    expected_summary=str(item.get("expected_summary") or item.get("expected") or "Imported rule"),
                    gate_label=str(item.get("gate_label") or item.get("gate") or "Anchor Match"),
                    hard_gate=bool(item.get("hard_gate", False)),
                    assertions=assertions,
                )
            )
        return out

