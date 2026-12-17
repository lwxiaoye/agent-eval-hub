from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from .crypto import SecretCipher
from .db import (
    AgentTargetRow,
    AnnotationRow,
    Database,
    DatasetBindingRow,
    DatasetRow,
    EvalCaseRow,
    EvalResultRow,
    EvalRunRow,
    EvalSettingRow,
    JudgeTemplateRow,
    ProjectRow,
)
from .repos import (
    DatasetsRepoMixin,
    JudgesAnnotationsRepoMixin,
    OtlpOpsRepoMixin,
    RunsRepoMixin,
)
from .repos._helpers import _short_id, _utc_now
from .schemas import (
    AgentTarget,
    AgentTargetCreate,
    AgentTargetUpdate,
    AnnotationInfo,
    EnvironmentSpec,
    EvalCase,
    EvalResultRecord,
    EvalRunInfo,
    JudgeCalibrationExample,
    JudgeTemplateInfo,
    ProjectCreate,
    ProjectInfo,
    RunSummary,
    ScoreItem,
    SpanRecord,
    StateVerifierSpec,
    TrialRecord,
)


class EvalRepository(
    DatasetsRepoMixin,
    RunsRepoMixin,
    JudgesAnnotationsRepoMixin,
    OtlpOpsRepoMixin,
):
    """PostgreSQL-backed CRUD & analytics repository composed from modular domain mixins."""

    def __init__(self, db: Database, cipher: SecretCipher | None = None) -> None:
        self.db = db
        self.cipher = cipher or SecretCipher("")

    # ------------------------- Persistent Runtime Settings -------------------------
    def get_setting(self, key: str) -> dict[str, Any] | None:
        with self.db.session() as s:
            row = s.get(EvalSettingRow, key)
            if row is None:
                return None
            return self.cipher.decrypt_config(dict(row.value or {}))

    def set_setting(self, key: str, value: dict[str, Any]) -> dict[str, Any]:
        encrypted = self.cipher.encrypt_config(dict(value or {}))
        now = _utc_now()
        with self.db.session() as s:
            row = s.get(EvalSettingRow, key)
            if row is None:
                row = EvalSettingRow(key=key, value=encrypted, updated_at=now)
                s.add(row)
            else:
                row.value = encrypted
                row.updated_at = now
            s.commit()
        return dict(value or {})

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

    # ------------------------- Agents (Batch-Optimized) -------------------------
    def list_agents(self, *, project_id: str | None = None) -> list[AgentTarget]:
        with self.db.session() as s:
            stmt = select(AgentTargetRow).order_by(AgentTargetRow.created_at.asc())
            if project_id:
                stmt = stmt.where(AgentTargetRow.project_id == project_id)
            rows = s.scalars(stmt).all()
            return [self._to_agent(r) for r in rows]

    def list_agents_bundle(self, *, project_id: str | None = None) -> list[tuple[AgentTarget, list[dict[str, Any]], list[EvalRunInfo]]]:
        """Batch-fetch agents, their bound datasets, and recent 6 runs without N+1 queries."""
        with self.db.session() as s:
            stmt = select(AgentTargetRow).order_by(AgentTargetRow.created_at.asc())
            if project_id:
                stmt = stmt.where(AgentTargetRow.project_id == project_id)
            agent_rows = s.scalars(stmt).all()
            if not agent_rows:
                return []

            agent_ids = [a.id for a in agent_rows]
            # 1. Batch fetch dataset bindings + dataset metadata + case counts
            binding_rows = s.execute(
                select(DatasetBindingRow.agent_id, DatasetRow.id, DatasetRow.name, DatasetRow.origin)
                .join(DatasetRow, DatasetBindingRow.dataset_id == DatasetRow.id)
                .where(DatasetBindingRow.agent_id.in_(agent_ids))
            ).all()
            ds_ids = list({r[1] for r in binding_rows})
            case_counts: dict[str, int] = {}
            if ds_ids:
                cnts = s.execute(
                    select(EvalCaseRow.dataset_id, func.count(EvalCaseRow.id))
                    .where(EvalCaseRow.dataset_id.in_(ds_ids))
                    .group_by(EvalCaseRow.dataset_id)
                ).all()
                case_counts = {str(d): int(c) for d, c in cnts}

            bound_map: dict[str, list[dict[str, Any]]] = {}
            for aid, ds_id, ds_name, ds_origin in binding_rows:
                bound_map.setdefault(aid, []).append(
                    {"id": ds_id, "name": ds_name, "case_count": case_counts.get(ds_id, 0), "origin": ds_origin}
                )

            # 2. Batch fetch recent runs for all agents in one query
            run_rows = s.scalars(
                select(EvalRunRow)
                .where(EvalRunRow.agent_id.in_(agent_ids))
                .order_by(EvalRunRow.created_at.desc(), EvalRunRow.seq.desc())
                .limit(max(60, len(agent_ids) * 8))
            ).all()
            runs_by_agent: dict[str, list[EvalRunInfo]] = {}
            for rr in run_rows:
                bucket = runs_by_agent.setdefault(rr.agent_id, [])
                if len(bucket) < 6:
                    bucket.append(self._to_run(rr, []))

            return [
                (self._to_agent(a), bound_map.get(a.id, []), runs_by_agent.get(a.id, []))
                for a in agent_rows
            ]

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

    # ------------------------- Row Mappers -------------------------
    def _to_agent(self, r: AgentTargetRow) -> AgentTarget:
        return AgentTarget(
            id=r.id,
            project_id=r.project_id or "default",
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
        env = EnvironmentSpec(**c.environment) if isinstance(c.environment, dict) else None
        verifiers = [StateVerifierSpec(**v) for v in (c.outcome_verifiers or []) if isinstance(v, dict)]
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
            status=c.status or "active",
            assertions=dict(c.assertions or {}),
            tools=list(c.tools or []),
            environment=env,
            outcome_verifiers=verifiers,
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
            total_run_tokens=int(r.total_run_tokens or r.total_tokens),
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
            outcome_checks=[ScoreItem(**oc) for oc in (r.outcome_checks or [])],
            sandbox_audit=list(r.sandbox_audit or []),
            spans=[SpanRecord(**sp) for sp in (r.spans or [])],
            trials=[TrialRecord(**t) for t in (r.trials or [])],
        )

    @staticmethod
    def _to_judge_template(r: JudgeTemplateRow) -> JudgeTemplateInfo:
        return JudgeTemplateInfo(
            id=r.id,
            project_id=r.project_id or "default",
            name=r.name,
            description=r.description,
            score_type=r.score_type,
            pass_threshold=float(r.pass_threshold),
            system_prompt=r.system_prompt,
            model=r.model,
            is_builtin=bool(r.is_builtin),
            calibration_examples=[
                JudgeCalibrationExample(**ex) for ex in (r.calibration_examples or []) if isinstance(ex, dict)
            ],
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
            project_id=r.project_id or "default",
            seq=int(r.seq),
            agent_id=r.agent_id,
            dataset_ids=list(r.dataset_ids or []),
            dataset_snapshots=dict(r.dataset_snapshots or {}),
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
