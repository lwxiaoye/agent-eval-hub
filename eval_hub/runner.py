from __future__ import annotations

import asyncio
import math
import uuid
from collections import defaultdict

from .adapters import AdapterRegistry
from .pricing import estimate_cost_usd
from .repository import EvalRepository
from .schemas import (
    AgentTarget,
    EvalCase,
    EvalResultRecord,
    EvalRunInfo,
    RunSummary,
    ScoreItem,
    SpanRecord,
    TargetOutput,
    TrialRecord,
)
from .scorers import BinaryLLMJudge, evaluate_case_output
from .simulator import UserSimulator


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 1)


class EvalRunner:
    """Async evaluation runner with concurrency control, pass@k/pass^k, and live progress persistence."""

    def __init__(
        self,
        repo: EvalRepository,
        registry: AdapterRegistry | None = None,
        judge: BinaryLLMJudge | None = None,
    ) -> None:
        self.repo = repo
        self.registry = registry or AdapterRegistry()
        self.judge = judge
        self.simulator = UserSimulator(
            api_base=judge.api_base if judge else "",
            api_key=judge.api_key if judge else "",
            model=judge.model if judge else "gpt-4o-mini",
        )
        self._cancelled: set[str] = set()

    def request_cancel(self, run_id: str) -> None:
        self._cancelled.add(run_id)

    async def execute_run(self, run_id: str, *, concurrency: int = 4, system_prompt_override: str = "") -> EvalRunInfo:
        run = self.repo.get_run(run_id, include_results=False)
        if run is None:
            raise ValueError(f"Run not found: {run_id}")
        target = self.repo.get_agent(run.agent_id)
        if target is None:
            self.repo.update_run_progress(run_id, status="failed", current_step="Agent target not found", finished=True)
            raise ValueError(f"Agent target not found: {run.agent_id}")
        if system_prompt_override.strip():
            cfg_copy = dict(target.config or {})
            cfg_copy["system_prompt"] = system_prompt_override.strip()
            target = target.model_copy(update={"config": cfg_copy})

        all_cases: list[EvalCase] = []
        for ds_id in run.dataset_ids:
            ds = self.repo.get_dataset(ds_id)
            if ds:
                all_cases.extend(ds.cases)

        if not all_cases:
            self.repo.update_run_progress(run_id, status="failed", current_step="No cases found in selected datasets", finished=True)
            return self.repo.get_run(run_id, include_results=True)  # type: ignore[return-value]

        self.repo.update_run_progress(
            run_id,
            status="running",
            progress=5.0,
            current_step=f"Executing {len(all_cases)} cases × k={run.repeat_k} on {target.short_name}",
        )

        try:
            adapter = self.registry.resolve(target)
        except Exception as exc:
            await asyncio.to_thread(
                self.repo.update_run_progress,
                run_id,
                status="failed",
                progress=100.0,
                current_step=f"Adapter error: {exc}",
                finished=True,
            )
            return self.repo.get_run(run_id, include_results=True)  # type: ignore[return-value]
        judge_templates = [
            tpl for tid in (run.judge_template_ids or []) if (tpl := self.repo.get_judge_template(tid)) is not None
        ]

        sem = asyncio.Semaphore(max(1, concurrency))
        completed_count = 0
        lock = asyncio.Lock()
        results: list[EvalResultRecord] = []

        async def _run_one(case: EvalCase) -> EvalResultRecord | None:
            nonlocal completed_count
            if run_id in self._cancelled:
                return None
            async with sem:
                if run_id in self._cancelled:
                    return None
                trials: list[TrialRecord] = []
                latencies: list[float] = []
                steps_list: list[int] = []
                prompt_tokens_list: list[int] = []
                completion_tokens_list: list[int] = []
                tokens_list: list[int] = []
                costs_list: list[float] = []
                model_name = str((target.config or {}).get("model") or "")
                custom_pricing = (target.config or {}).get("pricing")

                for trial_idx in range(1, max(1, run.repeat_k) + 1):
                    try:
                        sim_cfg = (case.assertions or {}).get("simulation") or (case.metadata or {}).get("simulation")
                        if isinstance(sim_cfg, dict) and sim_cfg:
                            out = await self.simulator.run_simulation(adapter, target, case, sim_cfg)
                        else:
                            out = await adapter.invoke(target, case)
                    except Exception as exc:
                        out = TargetOutput(
                            error=f"Adapter invocation error: {exc}",
                            spans=[SpanRecord(span_id=uuid.uuid4().hex[:8], name="adapter.exception", kind="err", start_ms=0, duration_ms=0, status="error")],
                        )
                    cost_usd = (
                        out.estimated_cost_usd
                        if out.estimated_cost_usd > 0
                        else estimate_cost_usd(
                            model=model_name,
                            prompt_tokens=out.prompt_tokens,
                            completion_tokens=out.completion_tokens,
                            total_tokens=out.total_tokens,
                            custom_pricing=custom_pricing,
                        )
                    )
                    scores, passed, hard_ok, fail_cat, diag = await evaluate_case_output(
                        case, out, grader_mode=run.grader_mode, judge=self.judge, judge_templates=judge_templates
                    )
                    trials.append(
                        TrialRecord(
                            trial_index=trial_idx,
                            passed=passed,
                            hard_gate_passed=hard_ok,
                            latency_ms=out.latency_ms,
                            ttft_ms=out.ttft_ms,
                            steps=out.steps,
                            prompt_tokens=out.prompt_tokens,
                            completion_tokens=out.completion_tokens,
                            total_tokens=out.total_tokens,
                            estimated_cost_usd=cost_usd,
                            failure_category=fail_cat,
                            diagnosis=diag,
                            answer=out.answer,
                            transcript=out.transcript,
                            tool_calls=out.tool_calls,
                            retrieved_chunks=out.retrieved_chunks,
                            scores=scores,
                            spans=out.spans,
                        )
                    )
                    latencies.append(out.latency_ms)
                    steps_list.append(out.steps)
                    prompt_tokens_list.append(out.prompt_tokens)
                    completion_tokens_list.append(out.completion_tokens)
                    tokens_list.append(out.total_tokens)
                    costs_list.append(cost_usd)

                trial_passes = [t.passed for t in trials]
                pass_at_k = 1.0 if any(trial_passes) else 0.0
                pass_pow_k = 1.0 if all(trial_passes) else 0.0
                overall_ok = all(trial_passes)
                overall_hard_ok = all(t.hard_gate_passed for t in trials)
                # Surface the first failing trial so failures are never masked by a later passing retry
                primary = next((t for t in trials if not t.passed), trials[-1])

                rec = EvalResultRecord(
                    id=f"res-{uuid.uuid4().hex[:8]}",
                    run_id=run_id,
                    dataset_id=case.dataset_id,
                    case_id=case.id,
                    case_title=case.title or case.prompt[:42],
                    dimension=case.dimension,
                    passed=overall_ok,
                    hard_gate_passed=overall_hard_ok,
                    pass_at_k=pass_at_k,
                    pass_pow_k=pass_pow_k,
                    latency_ms=round(sum(latencies) / len(latencies), 1),
                    ttft_ms=primary.ttft_ms,
                    steps=round(sum(steps_list) / len(steps_list)),
                    prompt_tokens=round(sum(prompt_tokens_list) / len(prompt_tokens_list)),
                    completion_tokens=round(sum(completion_tokens_list) / len(completion_tokens_list)),
                    total_tokens=round(sum(tokens_list) / len(tokens_list)),
                    estimated_cost_usd=round(sum(costs_list), 6),
                    failure_category=None if overall_ok else primary.failure_category,
                    diagnosis=primary.diagnosis,
                    prompt=case.prompt,
                    answer_preview=primary.answer[:600],
                    full_answer=primary.answer,
                    transcript=primary.transcript,
                    tool_calls=primary.tool_calls,
                    retrieved_chunks=primary.retrieved_chunks,
                    scores=primary.scores,
                    spans=primary.spans,
                    trials=trials,
                )
                await asyncio.to_thread(self.repo.add_result, rec)
                async with lock:
                    completed_count += 1
                    pct = 5.0 + (completed_count / len(all_cases)) * 90.0
                    await asyncio.to_thread(
                        self.repo.update_run_progress,
                        run_id,
                        progress=pct,
                        current_step=f"Evaluated {completed_count}/{len(all_cases)} · {case.id} ({'PASS' if overall_ok else 'FAIL'})",
                    )
                return rec

        gathered = await asyncio.gather(*[_run_one(c) for c in all_cases])
        results = [r for r in gathered if r is not None]

        if run_id in self._cancelled:
            self._cancelled.discard(run_id)
            summary = self._summarize(results)
            self.repo.update_run_progress(
                run_id, status="cancelled", progress=100.0, current_step="Cancelled by user", summary=summary, finished=True
            )
        else:
            summary = self._summarize(results)
            self.repo.update_run_progress(
                run_id, status="completed", progress=100.0, current_step="Completed", summary=summary, finished=True
            )
        return self.repo.get_run(run_id, include_results=True)  # type: ignore[return-value]

    @staticmethod
    def _summarize(results: list[EvalResultRecord]) -> RunSummary:
        if not results:
            return RunSummary()

        total = len(results)
        passed = sum(1 for r in results if r.passed)
        latencies = [r.latency_ms for r in results]
        steps = [r.steps for r in results]
        tokens = [r.total_tokens for r in results]
        costs = [r.estimated_cost_usd for r in results]

        hard_total = 0
        hard_pass = 0
        fail_counts: dict[str, int] = defaultdict(int)
        dim_buckets: dict[str, list[EvalResultRecord]] = defaultdict(list)
        kind_ms: dict[str, float] = defaultdict(float)

        for r in results:
            dim_buckets[r.dimension].append(r)
            if r.failure_category:
                fail_counts[r.failure_category] += 1
            for s in r.scores:
                if s.hard_gate:
                    hard_total += 1
                    if s.passed:
                        hard_pass += 1
            for sp in r.spans:
                kind_ms[sp.kind] += max(0.0, sp.duration_ms)

        dim_metrics = []
        for dim, bucket in dim_buckets.items():
            d_pass = round(sum(1 for x in bucket if x.passed) / len(bucket) * 100.0, 1)
            d_lat = round(sum(x.latency_ms for x in bucket) / len(bucket), 1)
            d_tok = round(sum(x.total_tokens for x in bucket) / len(bucket), 1)
            dim_metrics.append({"dimension": dim, "pass_rate": d_pass, "avg_latency_ms": d_lat, "avg_tokens": d_tok})

        total_span_ms = sum(kind_ms.values()) or 1.0
        split_labels = [
            ("llm", "LLM Reasoning"),
            ("tool", "Tools / Sub-Task"),
            ("kb", "Knowledge Search"),
            ("mem", "Memory Policy"),
        ]
        latency_split = []
        for k, label in split_labels:
            pct = round((kind_ms.get(k, 0.0) / total_span_ms) * 100.0)
            if pct > 0:
                latency_split.append({"label": label, "pct": pct, "kind": k})
        if not latency_split:
            latency_split = [{"label": "LLM Reasoning", "pct": 100, "kind": "llm"}]

        return RunSummary(
            total_cases=total,
            passed_cases=passed,
            pass_rate=round(passed / total * 100.0, 1),
            hard_gates_total=hard_total,
            hard_gates_passed=hard_pass,
            hard_gates_all_pass=(hard_pass == hard_total),
            avg_latency_ms=round(sum(latencies) / total, 1),
            p50_latency_ms=_percentile(latencies, 50),
            p95_latency_ms=_percentile(latencies, 95),
            avg_steps=round(sum(steps) / total, 2),
            avg_tokens=round(sum(tokens) / total, 1),
            total_tokens=int(sum(tokens)),
            total_cost_usd=round(sum(costs), 6),
            avg_cost_usd=round(sum(costs) / total, 6),
            failure_breakdown=dict(fail_counts),
            dimension_metrics=dim_metrics,
            latency_split=latency_split,
        )
