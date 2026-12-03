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


class JudgesAnnotationsRepoMixin:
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

