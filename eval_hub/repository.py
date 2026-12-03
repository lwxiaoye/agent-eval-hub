from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select

from .crypto import SecretCipher
from .db import (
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
from .pricing import estimate_cost_usd
from .schemas import (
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


def _short_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class EvalRepository:
    """PostgreSQL-backed CRUD & analytics repository for Agent Eval Hub."""

    def __init__(self, db: Database, cipher: SecretCipher | None = None) -> None:
        self.db = db
        self.cipher = cipher or SecretCipher("")

    # ------------------------- Projects -------------------------
    def ensure_default_project(self) -> None:
        with self.db.session() as s:
            if s.get(ProjectRow, "default") is None:
                s.add(
                    ProjectRow(
                        id="default",
                        name="默认工作空间",
                        description="默认评测中台项目空间",
                        created_at=_utc_now(),
                    )
                )
                s.commit()

    def list_projects(self) -> list[ProjectInfo]:
        self.ensure_default_project()
        with self.db.session() as s:
            rows = s.scalars(select(ProjectRow).order_by(ProjectRow.created_at.asc())).all()
            return [
                ProjectInfo(id=r.id, name=r.name, description=r.description, created_at=r.created_at)
                for r in rows
            ]

    def create_project(self, payload: ProjectCreate) -> ProjectInfo:
        pid = (payload.id or _short_id("proj")).strip()
        with self.db.session() as s:
            row = s.get(ProjectRow, pid)
            if row is None:
                row = ProjectRow(
                    id=pid,
                    name=payload.name.strip(),
                    description=payload.description.strip(),
                    created_at=_utc_now(),
                )
                s.add(row)
                s.commit()
                s.refresh(row)
            return ProjectInfo(id=row.id, name=row.name, description=row.description, created_at=row.created_at)

    def delete_project(self, project_id: str) -> bool:
        if project_id == "default":
            return False
        with self.db.session() as s:
            row = s.get(ProjectRow, project_id)
            if row is None:
                return False
            s.delete(row)
            s.commit()
            return True

    # ------------------------- Agents -------------------------
    def list_agents(self, *, project_id: str | None = None) -> list[AgentTarget]:
        with self.db.session() as s:
            stmt = select(AgentTargetRow).order_by(AgentTargetRow.created_at.asc())
            if project_id:
                stmt = stmt.where(AgentTargetRow.project_id == project_id)
            rows = s.scalars(stmt).all()
            return [self._to_agent(r) for r in rows]

    def get_agent(self, agent_id: str) -> AgentTarget | None:
        with self.db.session() as s:
            row = s.get(AgentTargetRow, agent_id)
            return self._to_agent(row) if row else None

    def create_agent(self, payload: AgentTargetCreate, *, project_id: str = "default") -> AgentTarget:
        agent_id = (payload.id or _short_id("agent")).strip()
        short_name = (payload.short_name or payload.name[:16]).strip()
        avatar = (payload.avatar or payload.name[:2].upper()).strip()[:4]
        with self.db.session() as s:
            row = s.get(AgentTargetRow, agent_id)
            if row is None:
                row = AgentTargetRow(
                    id=agent_id,
                    project_id=project_id or "default",
                    name=payload.name.strip(),
                    short_name=short_name,
                    avatar=avatar,
                    protocol=payload.protocol,
                    endpoint=payload.endpoint.strip(),
                    description=payload.description.strip(),
                    config=self.cipher.encrypt_config(dict(payload.config)),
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
                row.config = self.cipher.encrypt_config(dict(payload.config))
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
                merged = self.cipher.decrypt_config(dict(row.config or {}))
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
                row.config = self.cipher.encrypt_config(merged)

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
        judge_template_ids: list[str] | None = None,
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
                judge_template_ids=list(judge_template_ids or []),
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

    def recover_orphaned_runs(self) -> int:
        """Mark stale queued/running runs as failed after an unexpected server restart."""
        with self.db.session() as s:
            rows = s.scalars(select(EvalRunRow).where(EvalRunRow.status.in_(["queued", "running"]))).all()
            now = _utc_now()
            for row in rows:
                row.status = "failed"
                row.current_step = "Interrupted by server restart"
                row.finished_at = now
            if rows:
                s.commit()
            return len(rows)

    def get_run_status(self, run_id: str) -> RunStatusResponse | None:
        with self.db.session() as s:
            row = s.get(EvalRunRow, run_id)
            if row is None:
                return None
            return RunStatusResponse(
                id=row.id,
                seq=int(row.seq),
                agent_id=row.agent_id,
                status=row.status,
                progress=float(row.progress),
                current_step=row.current_step,
                label=row.label,
                summary=RunSummary(**(row.summary or {})),
                finished_at=row.finished_at,
            )

    def add_result(self, result: EvalResultRecord) -> None:
        with self.db.session() as s:
            full_ans = result.full_answer or result.answer_preview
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
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    total_tokens=result.total_tokens,
                    estimated_cost_usd=result.estimated_cost_usd,
                    failure_category=result.failure_category,
                    diagnosis=result.diagnosis,
                    prompt=result.prompt,
                    answer_preview=result.answer_preview[:1000],
                    full_answer=full_ans,
                    transcript=list(result.transcript),
                    tool_calls=list(result.tool_calls),
                    retrieved_chunks=list(result.retrieved_chunks),
                    scores=[sc.model_dump() for sc in result.scores],
                    spans=[sp.model_dump() for sp in result.spans],
                    trials=[tr.model_dump() for tr in result.trials],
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
                cost_d = 0.0
                base_ok = None
            else:
                base_ok = b.passed
                lat_d = round(r.latency_ms - b.latency_ms, 1)
                tok_d = r.total_tokens - b.total_tokens
                cost_d = round(r.estimated_cost_usd - b.estimated_cost_usd, 6)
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
                    cost_delta_usd=cost_d,
                    baseline_answer=(b.full_answer or b.answer_preview) if b else "",
                    current_answer=r.full_answer or r.answer_preview,
                    baseline_diagnosis=b.diagnosis if b else "",
                    current_diagnosis=r.diagnosis,
                )
            )
        return RunDiffResponse(
            baseline_run_id=baseline_run_id,
            current_run_id=current_run_id,
            pass_rate_delta=round(cur.summary.pass_rate - base.summary.pass_rate, 1),
            avg_latency_delta_ms=round(cur.summary.avg_latency_ms - base.summary.avg_latency_ms, 1),
            total_cost_delta_usd=round(cur.summary.total_cost_usd - base.summary.total_cost_usd, 6),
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

    # ------------------------- Judge Templates -------------------------
    def list_judge_templates(self) -> list[JudgeTemplateInfo]:
        with self.db.session() as s:
            rows = s.scalars(
                select(JudgeTemplateRow).order_by(JudgeTemplateRow.is_builtin.desc(), JudgeTemplateRow.created_at.desc())
            ).all()
            return [self._to_judge_template(r) for r in rows]

    def get_judge_template(self, template_id: str) -> JudgeTemplateInfo | None:
        with self.db.session() as s:
            row = s.get(JudgeTemplateRow, template_id)
            return self._to_judge_template(row) if row else None

    def create_judge_template(self, payload: JudgeTemplateCreate) -> JudgeTemplateInfo:
        tid = (payload.id or _short_id("judge")).strip()
        now = _utc_now()
        with self.db.session() as s:
            row = s.get(JudgeTemplateRow, tid)
            if row is None:
                row = JudgeTemplateRow(
                    id=tid,
                    name=payload.name.strip(),
                    description=payload.description.strip(),
                    score_type=payload.score_type,
                    pass_threshold=float(payload.pass_threshold),
                    system_prompt=payload.system_prompt.strip(),
                    model=payload.model.strip(),
                    is_builtin=bool(payload.is_builtin),
                    created_at=now,
                    updated_at=now,
                )
                s.add(row)
            else:
                row.name = payload.name.strip()
                row.description = payload.description.strip()
                row.score_type = payload.score_type
                row.pass_threshold = float(payload.pass_threshold)
                row.system_prompt = payload.system_prompt.strip()
                row.model = payload.model.strip()
                row.updated_at = now
            s.commit()
            s.refresh(row)
            return self._to_judge_template(row)

    def update_judge_template(self, template_id: str, payload: JudgeTemplateUpdate) -> JudgeTemplateInfo | None:
        with self.db.session() as s:
            row = s.get(JudgeTemplateRow, template_id)
            if row is None:
                return None
            if payload.name is not None:
                row.name = payload.name.strip()
            if payload.description is not None:
                row.description = payload.description.strip()
            if payload.score_type is not None:
                row.score_type = payload.score_type
            if payload.pass_threshold is not None:
                row.pass_threshold = float(payload.pass_threshold)
            if payload.system_prompt is not None:
                row.system_prompt = payload.system_prompt.strip()
            if payload.model is not None:
                row.model = payload.model.strip()
            row.updated_at = _utc_now()
            s.commit()
            s.refresh(row)
            return self._to_judge_template(row)

    def delete_judge_template(self, template_id: str) -> bool:
        with self.db.session() as s:
            row = s.get(JudgeTemplateRow, template_id)
            if row is None or row.is_builtin:
                return False
            s.delete(row)
            s.commit()
            return True

    # ------------------------- Human Annotations & Review Queue -------------------------
    def upsert_annotation(self, result_id: str, payload: AnnotationCreate) -> AnnotationInfo | None:
        with self.db.session() as s:
            res = s.get(EvalResultRow, result_id)
            if res is None:
                return None
            existing = s.scalar(select(AnnotationRow).where(AnnotationRow.result_id == result_id))
            now = _utc_now()
            clean_labels = [str(lb).strip() for lb in payload.labels if str(lb).strip()]
            if existing is None:
                row = AnnotationRow(
                    id=_short_id("ann"),
                    result_id=result_id,
                    run_id=res.run_id,
                    case_id=res.case_id,
                    verdict=payload.verdict,
                    score=payload.score,
                    labels=clean_labels,
                    comment=payload.comment.strip(),
                    reviewer=(payload.reviewer or "reviewer").strip(),
                    created_at=now,
                    updated_at=now,
                )
                s.add(row)
            else:
                row = existing
                row.verdict = payload.verdict
                row.score = payload.score
                row.labels = clean_labels
                row.comment = payload.comment.strip()
                row.reviewer = (payload.reviewer or "reviewer").strip()
                row.updated_at = now
            s.commit()
            s.refresh(row)
            return self._to_annotation(row)

    def get_annotation_queue(
        self,
        *,
        run_id: str | None = None,
        agent_id: str | None = None,
        status: str = "all",
        limit: int = 80,
    ) -> AnnotationQueueResponse:
        with self.db.session() as s:
            stmt = select(EvalResultRow, EvalRunRow.agent_id).join(EvalRunRow, EvalResultRow.run_id == EvalRunRow.id)
            if run_id:
                stmt = stmt.where(EvalResultRow.run_id == run_id)
            if agent_id:
                stmt = stmt.where(EvalRunRow.agent_id == agent_id)
            stmt = stmt.order_by(EvalRunRow.created_at.desc(), EvalResultRow.passed.asc(), EvalResultRow.id.asc()).limit(limit)
            rows = s.execute(stmt).all()

            result_ids = [r.id for r, _ in rows]
            ann_map: dict[str, AnnotationInfo] = {}
            if result_ids:
                anns = s.scalars(select(AnnotationRow).where(AnnotationRow.result_id.in_(result_ids))).all()
                for a in anns:
                    ann_map[a.result_id] = self._to_annotation(a)

            all_items: list[AnnotationQueueItem] = []
            reviewed = 0
            agreed = 0
            disagreed = 0
            fp = 0
            fn = 0

            for res_row, ag_id in rows:
                ann = ann_map.get(res_row.id)
                is_disagreed = False
                if ann is not None:
                    reviewed += 1
                    if ann.verdict in ("pass", "fail"):
                        human_ok = ann.verdict == "pass"
                        auto_ok = bool(res_row.passed)
                        if human_ok == auto_ok:
                            agreed += 1
                        else:
                            disagreed += 1
                            is_disagreed = True
                            if auto_ok and not human_ok:
                                fp += 1
                            elif (not auto_ok) and human_ok:
                                fn += 1

                all_items.append(
                    AnnotationQueueItem(
                        result_id=res_row.id,
                        run_id=res_row.run_id,
                        agent_id=ag_id,
                        dataset_id=res_row.dataset_id,
                        case_id=res_row.case_id,
                        case_title=res_row.case_title,
                        dimension=res_row.dimension,
                        auto_passed=bool(res_row.passed),
                        hard_gate_passed=bool(res_row.hard_gate_passed),
                        latency_ms=float(res_row.latency_ms),
                        total_tokens=int(res_row.total_tokens),
                        failure_category=res_row.failure_category,
                        diagnosis=res_row.diagnosis,
                        prompt=res_row.prompt or "",
                        full_answer=res_row.full_answer or res_row.answer_preview,
                        scores=[ScoreItem(**sc) for sc in (res_row.scores or [])],
                        annotation=ann,
                        disagreed=is_disagreed,
                    )
                )

            decided = agreed + disagreed
            agreement_rate = round((agreed / decided) * 100.0, 1) if decided > 0 else None
            summary = AnnotationAlignmentSummary(
                total_items=len(all_items),
                reviewed_count=reviewed,
                unreviewed_count=len(all_items) - reviewed,
                agreed_count=agreed,
                disagreed_count=disagreed,
                false_positive_count=fp,
                false_negative_count=fn,
                agreement_rate=agreement_rate,
            )

            if status == "unreviewed":
                filtered = [x for x in all_items if x.annotation is None]
            elif status == "reviewed":
                filtered = [x for x in all_items if x.annotation is not None]
            elif status == "disagreed":
                filtered = [x for x in all_items if x.disagreed]
            else:
                filtered = all_items

            return AnnotationQueueResponse(summary=summary, items=filtered)

    def promote_result_to_dataset(self, result_id: str, payload: PromoteToDatasetRequest) -> DatasetInfo | None:
        with self.db.session() as s:
            res = s.get(EvalResultRow, result_id)
            if res is None:
                return None
            run = s.get(EvalRunRow, res.run_id)
            agent_id = run.agent_id if run else None
            prompt_text = (res.prompt or res.case_title or "").strip()
            if not prompt_text:
                return None

            assertions: dict[str, Any] = {}
            if payload.expected_anchors:
                assertions["expected_anchors"] = [a.strip() for a in payload.expected_anchors if a.strip()]

            case_input = EvalCaseInput(
                id=f"REG-{uuid.uuid4().hex[:5].upper()}",
                title=f"[回归] {res.case_title[:48]}",
                dimension=res.dimension or "regression",
                actor="user",
                prompt=prompt_text,
                expected_summary=(payload.expected_summary or f"来自人工复核沉淀（原用例 {res.case_id}）").strip(),
                gate_label="HARD: Regression" if payload.hard_gate else "Regression Check",
                hard_gate=bool(payload.hard_gate),
                assertions=assertions,
                metadata={"source_result_id": res.id, "source_run_id": res.run_id, "source_case_id": res.case_id},
            )

            target_ds_id = (payload.dataset_id or "").strip()
            if target_ds_id:
                ds_row = s.get(DatasetRow, target_ds_id)
                if ds_row is None or ds_row.origin == "system":
                    return None
                existing_count = s.scalar(select(func.count(EvalCaseRow.id)).where(EvalCaseRow.dataset_id == target_ds_id)) or 0
                pk_id = f"{target_ds_id}:{case_input.id}"
                s.add(
                    EvalCaseRow(
                        id=pk_id,
                        dataset_id=target_ds_id,
                        title=case_input.title,
                        dimension=case_input.dimension,
                        actor=case_input.actor,
                        prompt=case_input.prompt,
                        expected_summary=case_input.expected_summary,
                        gate_label=case_input.gate_label,
                        hard_gate=case_input.hard_gate,
                        assertions=case_input.assertions,
                        extra_metadata=case_input.metadata,
                        sort_order=int(existing_count),
                    )
                )
                ds_row.updated_at = _utc_now()
                s.commit()
                return self.get_dataset(target_ds_id)

        ds_name = payload.new_dataset_name.strip() or f"人工复核回归集 · {res.case_id}"
        return self.create_dataset(
            DatasetCreate(
                name=ds_name,
                description="由人工标注复核队列一键沉淀的高价值回归评测集。",
                origin="custom",
                tags=["人工沉淀", "回归集"],
                bound_agent_ids=[agent_id] if agent_id else [],
                cases=[case_input],
            )
        )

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

    # ------------------------- Row Mappers -------------------------
    def _to_agent(self, r: AgentTargetRow) -> AgentTarget:
        return AgentTarget(
            id=r.id,
            name=r.name,
            short_name=r.short_name,
            avatar=r.avatar,
            protocol=r.protocol,
            endpoint=r.endpoint,
            description=r.description,
            config=self.cipher.decrypt_config(dict(r.config or {})),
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
            turns=list(c.turns or []),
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
            prompt_tokens=int(r.prompt_tokens or 0),
            completion_tokens=int(r.completion_tokens or 0),
            total_tokens=int(r.total_tokens),
            estimated_cost_usd=float(r.estimated_cost_usd or 0.0),
            failure_category=r.failure_category,
            diagnosis=r.diagnosis,
            prompt=r.prompt or "",
            answer_preview=r.answer_preview,
            full_answer=r.full_answer or r.answer_preview,
            transcript=list(r.transcript or []),
            tool_calls=list(r.tool_calls or []),
            retrieved_chunks=list(r.retrieved_chunks or []),
            scores=[ScoreItem(**s) for s in (r.scores or [])],
            spans=[SpanRecord(**sp) for sp in (r.spans or [])],
            trials=[TrialRecord(**t) for t in (r.trials or [])],
        )

    @staticmethod
    def _to_judge_template(r: JudgeTemplateRow) -> JudgeTemplateInfo:
        return JudgeTemplateInfo(
            id=r.id,
            name=r.name,
            description=r.description,
            score_type=r.score_type,
            pass_threshold=float(r.pass_threshold),
            system_prompt=r.system_prompt,
            model=r.model,
            is_builtin=bool(r.is_builtin),
            created_at=r.created_at,
            updated_at=r.updated_at,
        )

    @staticmethod
    def _to_annotation(r: AnnotationRow) -> AnnotationInfo:
        return AnnotationInfo(
            id=r.id,
            result_id=r.result_id,
            run_id=r.run_id,
            case_id=r.case_id,
            verdict=r.verdict,
            score=r.score,
            labels=list(r.labels or []),
            comment=r.comment,
            reviewer=r.reviewer,
            created_at=r.created_at,
            updated_at=r.updated_at,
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
            judge_template_ids=list(r.judge_template_ids or []),
            baseline_run_id=r.baseline_run_id,
            label=r.label,
            summary=RunSummary(**(r.summary or {})),
            created_at=r.created_at,
            finished_at=r.finished_at,
            results=results,
        )
