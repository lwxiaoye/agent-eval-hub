from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select

from ..db import (
    AnnotationRow,
    DatasetRow,
    EvalCaseRow,
    EvalResultRow,
    EvalRunRow,
    JudgeTemplateRow,
    OnlineEvalEventRow,
)
from ..schemas import (
    AnnotationAlignmentSummary,
    AnnotationCreate,
    AnnotationInfo,
    AnnotationQueueItem,
    AnnotationQueueResponse,
    DatasetCreate,
    DatasetInfo,
    EvalCaseInput,
    JudgeCalibrationExample,
    JudgeTemplateCreate,
    JudgeTemplateInfo,
    JudgeTemplateUpdate,
    PromoteToDatasetRequest,
    ScoreItem,
)
from ..stats import classification_metrics
from ._helpers import _short_id, _utc_now


class JudgesAnnotationsRepoMixin:
    # ------------------------- Judge Templates -------------------------
    def list_judge_templates(self, *, project_id: str | None = None) -> list[JudgeTemplateInfo]:
        with self.db.session() as s:
            stmt = select(JudgeTemplateRow).order_by(
                JudgeTemplateRow.is_builtin.desc(), JudgeTemplateRow.created_at.desc()
            )
            if project_id:
                stmt = stmt.where((JudgeTemplateRow.is_builtin.is_(True)) | (JudgeTemplateRow.project_id == project_id))
            rows = s.scalars(stmt).all()
            return [self._to_judge_template(r) for r in rows]

    def get_judge_template(self, template_id: str) -> JudgeTemplateInfo | None:
        with self.db.session() as s:
            row = s.get(JudgeTemplateRow, template_id)
            return self._to_judge_template(row) if row else None

    def create_judge_template(self, payload: JudgeTemplateCreate, *, project_id: str = "default") -> JudgeTemplateInfo:
        tid = (payload.id or _short_id("judge")).strip()
        now = _utc_now()
        cal_list = [ex.model_dump(mode="json") for ex in (payload.calibration_examples or [])]
        with self.db.session() as s:
            row = s.get(JudgeTemplateRow, tid)
            if row is None:
                row = JudgeTemplateRow(
                    id=tid,
                    project_id=project_id or "default",
                    name=payload.name.strip(),
                    description=payload.description.strip(),
                    score_type=payload.score_type,
                    pass_threshold=float(payload.pass_threshold),
                    system_prompt=payload.system_prompt.strip(),
                    model=payload.model.strip(),
                    is_builtin=bool(payload.is_builtin),
                    calibration_examples=cal_list,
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
                if cal_list:
                    row.calibration_examples = cal_list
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
            if payload.calibration_examples is not None:
                row.calibration_examples = [ex.model_dump(mode="json") for ex in payload.calibration_examples]
            row.updated_at = _utc_now()
            s.commit()
            s.refresh(row)
            return self._to_judge_template(row)

    def add_judge_calibration_example(
        self, template_id: str, example: JudgeCalibrationExample
    ) -> JudgeTemplateInfo | None:
        with self.db.session() as s:
            row = s.get(JudgeTemplateRow, template_id)
            if row is None:
                return None
            existing = list(row.calibration_examples or [])
            # Avoid duplicates by source_result_id
            if example.source_result_id:
                existing = [e for e in existing if e.get("source_result_id") != example.source_result_id]
            existing.append(example.model_dump(mode="json"))
            row.calibration_examples = existing[-8:]  # Keep latest 8 crisp few-shot calibration examples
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
    def upsert_annotation(
        self,
        result_id: str,
        payload: AnnotationCreate,
        *,
        project_id: str = "default",
    ) -> AnnotationInfo | None:
        reviewer_name = (payload.reviewer or "reviewer").strip() or "reviewer"
        with self.db.session() as s:
            res = s.get(EvalResultRow, result_id)
            online_ev = None if res is not None else s.get(OnlineEvalEventRow, result_id)
            if res is None and online_ev is None:
                return None

            run_id = res.run_id if res is not None else f"online:{online_ev.service_name}"  # type: ignore[union-attr]
            case_id = res.case_id if res is not None else online_ev.case_id  # type: ignore[union-attr]
            eff_proj = project_id or (online_ev.project_id if online_ev else "default")

            existing = s.scalar(
                select(AnnotationRow).where(
                    AnnotationRow.result_id == result_id,
                    AnnotationRow.reviewer == reviewer_name,
                )
            )
            now = _utc_now()
            clean_labels = [str(lb).strip() for lb in payload.labels if str(lb).strip()]
            if existing is None:
                row = AnnotationRow(
                    id=_short_id("ann"),
                    project_id=eff_proj,
                    result_id=result_id,
                    run_id=run_id,
                    case_id=case_id,
                    verdict=payload.verdict,
                    score=payload.score,
                    labels=clean_labels,
                    comment=payload.comment.strip(),
                    reviewer=reviewer_name,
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
                row.updated_at = now
            s.commit()
            s.refresh(row)
            return self._to_annotation(row)

    @staticmethod
    def _consensus_verdict(anns: list[AnnotationInfo]) -> AnnotationInfo | None:
        if not anns:
            return None
        if len(anns) == 1:
            return anns[0]
        # Majority vote over decided verdicts ('pass'/'fail'); fall back to latest annotation
        ordered = sorted(anns, key=lambda x: x.updated_at, reverse=True)
        passes = sum(1 for a in anns if a.verdict == "pass")
        fails = sum(1 for a in anns if a.verdict == "fail")
        if passes > fails:
            return next((a for a in ordered if a.verdict == "pass"), ordered[0])
        if fails > passes:
            return next((a for a in ordered if a.verdict == "fail"), ordered[0])
        return ordered[0]

    def get_annotation_queue(
        self,
        *,
        run_id: str | None = None,
        agent_id: str | None = None,
        project_id: str | None = None,
        status: str = "all",
        limit: int = 80,
    ) -> AnnotationQueueResponse:
        with self.db.session() as s:
            stmt = select(EvalResultRow, EvalRunRow.agent_id).join(EvalRunRow, EvalResultRow.run_id == EvalRunRow.id)
            if run_id:
                stmt = stmt.where(EvalResultRow.run_id == run_id)
            if agent_id:
                stmt = stmt.where(EvalRunRow.agent_id == agent_id)
            if project_id:
                stmt = stmt.where(EvalRunRow.project_id == project_id)
            stmt = stmt.order_by(EvalRunRow.created_at.desc(), EvalResultRow.passed.asc(), EvalResultRow.id.asc()).limit(limit)
            offline_rows = s.execute(stmt).all()

            online_rows: list[OnlineEvalEventRow] = []
            if not run_id:
                onl_stmt = select(OnlineEvalEventRow).order_by(OnlineEvalEventRow.created_at.desc()).limit(min(40, limit))
                if agent_id:
                    onl_stmt = onl_stmt.where(OnlineEvalEventRow.agent_id == agent_id)
                if project_id:
                    onl_stmt = onl_stmt.where(OnlineEvalEventRow.project_id == project_id)
                online_rows = list(s.scalars(onl_stmt).all())

            all_ids = [r.id for r, _ in offline_rows] + [ev.id for ev in online_rows]
            ann_map: dict[str, list[AnnotationInfo]] = {}
            reviewers: set[str] = set()
            if all_ids:
                anns = s.scalars(select(AnnotationRow).where(AnnotationRow.result_id.in_(all_ids))).all()
                for a in anns:
                    info = self._to_annotation(a)
                    ann_map.setdefault(a.result_id, []).append(info)
                    reviewers.add(info.reviewer)

            all_items: list[AnnotationQueueItem] = []
            reviewed = 0
            tp = tn = fp = fn = 0

            def _append_item(
                *,
                item_id: str,
                source: str,
                item_run_id: str,
                item_agent_id: str,
                dataset_id: str,
                case_id: str,
                case_title: str,
                dimension: str,
                auto_ok: bool,
                hard_ok: bool,
                latency_ms: float,
                total_tokens: int,
                failure_category: str | None,
                diagnosis: str,
                prompt: str,
                full_answer: str,
                scores: list[ScoreItem],
            ) -> None:
                nonlocal reviewed, tp, tn, fp, fn
                item_anns = ann_map.get(item_id, [])
                primary_ann = self._consensus_verdict(item_anns)
                is_disagreed = False
                if primary_ann is not None:
                    reviewed += 1
                    if primary_ann.verdict in ("pass", "fail"):
                        human_ok = primary_ann.verdict == "pass"
                        if auto_ok and human_ok:
                            tp += 1
                        elif (not auto_ok) and (not human_ok):
                            tn += 1
                        elif auto_ok and (not human_ok):
                            fp += 1
                            is_disagreed = True
                        elif (not auto_ok) and human_ok:
                            fn += 1
                            is_disagreed = True

                all_items.append(
                    AnnotationQueueItem(
                        result_id=item_id,
                        source=source,  # type: ignore[arg-type]
                        run_id=item_run_id,
                        agent_id=item_agent_id,
                        dataset_id=dataset_id,
                        case_id=case_id,
                        case_title=case_title,
                        dimension=dimension,
                        auto_passed=auto_ok,
                        hard_gate_passed=hard_ok,
                        latency_ms=latency_ms,
                        total_tokens=total_tokens,
                        failure_category=failure_category,
                        diagnosis=diagnosis,
                        prompt=prompt,
                        full_answer=full_answer,
                        scores=scores,
                        annotation=primary_ann,
                        annotations=item_anns,
                        disagreed=is_disagreed,
                    )
                )

            # Put production online alerts first when viewing all history
            for ev in online_rows:
                _append_item(
                    item_id=ev.id,
                    source="online_otlp",
                    item_run_id=f"online:{ev.service_name}",
                    item_agent_id=ev.agent_id or ev.service_name,
                    dataset_id=f"otlp:{ev.service_name}",
                    case_id=ev.case_id,
                    case_title=ev.case_title,
                    dimension="线上告警",
                    auto_ok=bool(ev.passed),
                    hard_ok=bool(ev.passed),
                    latency_ms=float(ev.latency_ms),
                    total_tokens=int(ev.total_tokens),
                    failure_category="online_eval_fail" if not ev.passed else None,
                    diagnosis=ev.diagnosis,
                    prompt=ev.prompt,
                    full_answer=ev.answer,
                    scores=[ScoreItem(**sc) for sc in (ev.scores or [])],
                )

            for res_row, ag_id in offline_rows:
                _append_item(
                    item_id=res_row.id,
                    source="offline_run",
                    item_run_id=res_row.run_id,
                    item_agent_id=ag_id,
                    dataset_id=res_row.dataset_id,
                    case_id=res_row.case_id,
                    case_title=res_row.case_title,
                    dimension=res_row.dimension,
                    auto_ok=bool(res_row.passed),
                    hard_ok=bool(res_row.hard_gate_passed),
                    latency_ms=float(res_row.latency_ms),
                    total_tokens=int(res_row.total_tokens),
                    failure_category=res_row.failure_category,
                    diagnosis=res_row.diagnosis,
                    prompt=res_row.prompt or "",
                    full_answer=res_row.full_answer or res_row.answer_preview,
                    scores=[ScoreItem(**sc) for sc in (res_row.scores or [])],
                )

            agreed = tp + tn
            disagreed = fp + fn
            decided = agreed + disagreed
            agreement_rate = round((agreed / decided) * 100.0, 1) if decided > 0 else None
            metrics = classification_metrics(tp, tn, fp, fn)
            summary = AnnotationAlignmentSummary(
                total_items=len(all_items),
                reviewed_count=reviewed,
                unreviewed_count=len(all_items) - reviewed,
                agreed_count=agreed,
                disagreed_count=disagreed,
                false_positive_count=fp,
                false_negative_count=fn,
                agreement_rate=agreement_rate,
                cohens_kappa=metrics["cohens_kappa"],
                precision=metrics["precision"],
                recall=metrics["recall"],
                f1=metrics["f1"],
                unique_reviewers=len(reviewers),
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

    def promote_result_to_dataset(
        self,
        result_id: str,
        payload: PromoteToDatasetRequest,
        *,
        project_id: str = "default",
    ) -> DatasetInfo | None:
        with self.db.session() as s:
            res = s.get(EvalResultRow, result_id)
            online_ev = None if res is not None else s.get(OnlineEvalEventRow, result_id)
            if res is None and online_ev is None:
                return None

            if res is not None:
                run = s.get(EvalRunRow, res.run_id)
                agent_id = run.agent_id if run else None
                prompt_text = (res.prompt or res.case_title or "").strip()
                case_title = res.case_title
                case_dim = res.dimension or "regression"
                src_case_id = res.case_id
                src_run_id = res.run_id
            else:
                assert online_ev is not None
                agent_id = online_ev.agent_id
                prompt_text = (online_ev.prompt or online_ev.case_title or "").strip()
                case_title = online_ev.case_title
                case_dim = "线上回归"
                src_case_id = online_ev.case_id
                src_run_id = f"online:{online_ev.service_name}"

            if not prompt_text:
                return None

            assertions: dict[str, Any] = dict(payload.assertions or {})
            if payload.expected_anchors:
                assertions["expected_anchors"] = [a.strip() for a in payload.expected_anchors if a.strip()]
            if payload.forbidden_terms:
                assertions["forbidden_terms"] = [a.strip() for a in payload.forbidden_terms if a.strip()]
            if payload.expect_refusal:
                assertions["expect_refusal"] = True

            case_input = EvalCaseInput(
                id=f"REG-{uuid.uuid4().hex[:5].upper()}",
                title=f"[回归] {case_title[:48]}",
                dimension=case_dim,
                actor="user",
                prompt=prompt_text,
                expected_summary=(payload.expected_summary or f"来自人工复核沉淀（原用例 {src_case_id}）").strip(),
                gate_label="HARD: Regression" if payload.hard_gate else "Regression Check",
                hard_gate=bool(payload.hard_gate),
                assertions=assertions,
                outcome_verifiers=list(payload.outcome_verifiers or []),
                metadata={"source_result_id": result_id, "source_run_id": src_run_id, "source_case_id": src_case_id},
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
                        status="active",
                        assertions=case_input.assertions,
                        tools=[],
                        environment=None,
                        outcome_verifiers=[v.model_dump(mode="json") for v in case_input.outcome_verifiers],
                        extra_metadata=case_input.metadata,
                        sort_order=int(existing_count),
                    )
                )
                ds_row.version = self._bump_version(ds_row.version)
                ds_row.updated_at = _utc_now()
                s.flush()
                self._save_dataset_snapshot(s, ds_row)
                s.commit()
                return self.get_dataset(target_ds_id)

        ds_name = payload.new_dataset_name.strip() or f"人工复核回归集 · {src_case_id}"
        return self.create_dataset(
            DatasetCreate(
                name=ds_name,
                description="由人工标注复核队列一键沉淀的高价值回归评测集。",
                origin="custom",
                tags=["人工沉淀", "回归集"],
                bound_agent_ids=[agent_id] if agent_id else [],
                cases=[case_input],
            ),
            project_id=project_id,
        )
