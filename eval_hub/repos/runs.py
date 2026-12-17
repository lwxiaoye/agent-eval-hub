from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import AgentTargetRow, EvalResultRow, EvalRunRow
from ..schemas import (
    EvalResultRecord,
    EvalRunInfo,
    RunDiffItem,
    RunDiffResponse,
    RunStatusResponse,
    RunSummary,
)
from ..stats import mcnemar_p_value
from ._helpers import _case_key, _short_id, _utc_now


class RunsRepoMixin:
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
        project_id: str | None = None,
    ) -> EvalRunInfo:
        snapshots: dict[str, dict[str, Any]] = {}
        for ds_id in dataset_ids:
            ref = self.get_latest_snapshot_ref(ds_id)
            if ref:
                snapshots[ds_id] = ref

        # Retry on concurrent unique(agent_id, seq) collision
        for _attempt in range(5):
            run_id = _short_id("run")
            with self.db.session() as s:
                ag = s.get(AgentTargetRow, agent_id)
                eff_project = project_id or (ag.project_id if ag else "default") or "default"
                max_seq = s.scalar(select(func.max(EvalRunRow.seq)).where(EvalRunRow.agent_id == agent_id))
                seq = int(max_seq or 0) + 1
                base_id = baseline_run_id
                if base_id is None:
                    base_id = s.scalar(
                        select(EvalRunRow.id)
                        .where(EvalRunRow.agent_id == agent_id, EvalRunRow.status == "completed")
                        .order_by(EvalRunRow.seq.desc())
                        .limit(1)
                    )
                row = EvalRunRow(
                    id=run_id,
                    project_id=eff_project,
                    seq=seq,
                    agent_id=agent_id,
                    dataset_ids=list(dataset_ids),
                    dataset_snapshots=snapshots,
                    status=status,
                    progress=0.0,
                    current_step="Queued",
                    repeat_k=repeat_k,
                    grader_mode=grader_mode,
                    judge_template_ids=list(judge_template_ids or []),
                    baseline_run_id=base_id,
                    label=label or f"Run #{seq:02d}",
                    summary=RunSummary().model_dump(),
                    created_at=_utc_now(),
                )
                s.add(row)
                try:
                    s.commit()
                    s.refresh(row)
                    return self._to_run(row, [])
                except IntegrityError:
                    s.rollback()
                    continue
        raise RuntimeError(f"Failed to allocate unique run seq for agent '{agent_id}' after retries")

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
                    total_run_tokens=result.total_run_tokens or result.total_tokens,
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
                    outcome_checks=[oc.model_dump() for oc in result.outcome_checks],
                    sandbox_audit=list(result.sandbox_audit),
                    spans=[sp.model_dump() for sp in result.spans],
                    trials=[tr.model_dump() for tr in result.trials],
                )
            )
            s.commit()

    def list_runs(
        self,
        *,
        agent_id: str | None = None,
        project_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[EvalRunInfo]:
        with self.db.session() as s:
            stmt = select(EvalRunRow).order_by(EvalRunRow.created_at.desc(), EvalRunRow.seq.desc())
            if agent_id:
                stmt = stmt.where(EvalRunRow.agent_id == agent_id)
            if project_id:
                stmt = stmt.where(EvalRunRow.project_id == project_id)
            rows = s.scalars(stmt.offset(max(0, offset)).limit(max(1, min(200, limit)))).all()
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

        # Key by composite (dataset_id, case_id) to avoid cross-suite collisions
        base_map = {_case_key(r.dataset_id, r.case_id): r for r in base.results}
        items: list[RunDiffItem] = []
        fixed = 0
        regressed = 0
        paired = 0
        for r in cur.results:
            ckey = _case_key(r.dataset_id, r.case_id)
            b = base_map.get(ckey)
            if b is None:
                delta = "new"
                lat_d = 0.0
                tok_d = 0
                cost_d = 0.0
                base_ok = None
            else:
                paired += 1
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
                    case_key=ckey,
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

        p_val = mcnemar_p_value(fixed, regressed)
        sig = (fixed + regressed) > 0 and p_val < 0.05
        warning = ""
        if paired < 20:
            warning = f"配对样本仅 {paired} 题（< 20），通过率波动可能受随机噪声影响（McNemar p={p_val:.4f}）"
        return RunDiffResponse(
            baseline_run_id=baseline_run_id,
            current_run_id=current_run_id,
            pass_rate_delta=round(cur.summary.pass_rate - base.summary.pass_rate, 1),
            avg_latency_delta_ms=round(cur.summary.avg_latency_ms - base.summary.avg_latency_ms, 1),
            total_cost_delta_usd=round(cur.summary.total_cost_usd - base.summary.total_cost_usd, 6),
            fixed_count=fixed,
            regression_count=regressed,
            mcnemar_p_value=p_val,
            statistically_significant=sig,
            sample_size_warning=warning,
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
                    "traceId": f"{run.id}-{res.dataset_id}-{res.case_id}",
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
                            "eval.dataset_id": res.dataset_id,
                            "eval.case_id": res.case_id,
                            "eval.passed": res.passed,
                        }
                    },
                    "scopeSpans": [{"scope": {"name": "eval_hub.runner"}, "spans": spans}],
                }
            )
        return {"resourceSpans": resource_spans}
