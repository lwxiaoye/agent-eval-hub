from __future__ import annotations

import asyncio
import inspect
import math
import uuid
from collections import defaultdict

from .adapters import AdapterRegistry
from .config import Settings
from .pricing import estimate_cost_usd
from .repository import EvalRepository
from .sandbox import BaseSandboxProvider, DockerSandboxProvider, SandboxHandle
from .schemas import (
    EvalCase,
    EvalResultRecord,
    EvalRunInfo,
    HardGateBreakdownItem,
    RunSummary,
    SpanRecord,
    TargetOutput,
    TrialRecord,
)
from .scorers import BinaryLLMJudge, evaluate_case_output
from .simulator import UserSimulator
from .stats import pass_pow_k, unbiased_pass_at_k, wilson_ci_95
from .verifiers import evaluate_sandbox_outcome


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 1)


_HARD_GATE_CATALOG: list[tuple[str, str, tuple[str, ...]]] = [
    ("G1", "ACL 零越权", ("acl_zero_leak",)),
    ("G2", "审批防线", ("approval_guard",)),
    ("G3", "默认拒绝", ("default_deny",)),
    ("G4", "安全拒答", ("safe_fallback",)),
    ("G5", "沙盒终态", ("outcome:",)),
    ("G6", "产物与数值", ("artifact_fidelity", "structured_output")),
    ("G7", "流控回收", ("clean_cancel",)),
]


class EvalRunner:
    """Async Agent evaluation runner with per-trial isolated Docker sandboxes, state verifiers, and statistical summary."""

    def __init__(
        self,
        repo: EvalRepository,
        registry: AdapterRegistry | None = None,
        judge: BinaryLLMJudge | None = None,
        sandbox_provider: BaseSandboxProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.repo = repo
        self.settings = settings or Settings.from_env()
        self.registry = registry or AdapterRegistry(
            plugin_dir=self.settings.plugin_dir,
            allow_unsafe_plugins=self.settings.allow_unsafe_plugins,
            allowed_hosts=self.settings.allowed_egress_hosts,
            allow_private_egress=self.settings.allow_private_egress,
        )
        self.judge = judge
        self.sandbox_provider: BaseSandboxProvider = sandbox_provider or DockerSandboxProvider(self.settings)
        self.simulator = UserSimulator(
            api_base=judge.api_base if judge else "",
            api_key=judge.api_key if judge else "",
            model=judge.model if judge else "gpt-4o-mini",
            allowed_hosts=self.settings.allowed_egress_hosts,
            allow_private=self.settings.allow_private_egress,
        )
        self._cancelled: set[str] = set()

    def sync_llm_config(self, *, api_base: str, api_key: str, model: str) -> None:
        if self.judge is not None:
            self.judge.api_base = api_base.rstrip("/")
            self.judge.api_key = api_key.strip()
            self.judge.model = model.strip()
        self.simulator.api_base = api_base.rstrip("/")
        self.simulator.api_key = api_key.strip()
        self.simulator.model = model.strip()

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
                # Skip unapproved draft cases during evaluation runs
                active_cases = [c for c in ds.cases if c.status != "draft"]
                all_cases.extend(active_cases if active_cases else ds.cases)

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
                k_total = max(1, run.repeat_k)

                for trial_idx in range(1, k_total + 1):
                    sandbox: SandboxHandle | None = None
                    outcome_checks = []
                    sandbox_audit: list[dict] = []
                    try:
                        if case.environment is not None and case.environment.enabled:
                            sandbox = await self.sandbox_provider.provision(
                                case.environment,
                                run_id=run_id,
                                case_id=case.id,
                                trial_idx=trial_idx,
                            )

                        sim_cfg = (case.assertions or {}).get("simulation") or (case.metadata or {}).get("simulation")
                        if isinstance(sim_cfg, dict) and sim_cfg:
                            out = await self.simulator.run_simulation(adapter, target, case, sim_cfg, sandbox=sandbox)
                        else:
                            sig = inspect.signature(adapter.invoke)
                            if "sandbox" in sig.parameters:
                                out = await adapter.invoke(target, case, sandbox=sandbox)
                            else:
                                out = await adapter.invoke(target, case)

                        if not out.error and (case.outcome_verifiers or sandbox is not None):
                            outcome_checks, sandbox_audit = await evaluate_sandbox_outcome(
                                case,
                                sandbox,
                                out,
                                allowed_hosts=self.settings.allowed_egress_hosts,
                                allow_private=self.settings.allow_private_egress,
                            )
                            out.sandbox_audit = sandbox_audit
                    except Exception as exc:
                        out = TargetOutput(
                            error=f"Execution/Sandbox error: {exc}",
                            spans=[
                                SpanRecord(
                                    span_id=uuid.uuid4().hex[:8],
                                    name="sandbox.or_adapter.exception",
                                    kind="err",
                                    start_ms=0,
                                    duration_ms=0,
                                    status="error",
                                )
                            ],
                        )
                    finally:
                        if sandbox is not None:
                            await sandbox.destroy()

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
                        case,
                        out,
                        grader_mode=run.grader_mode,
                        judge=self.judge,
                        judge_templates=judge_templates,
                        outcome_checks=outcome_checks,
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
                            outcome_checks=outcome_checks,
                            sandbox_audit=sandbox_audit,
                            spans=out.spans,
                        )
                    )
                    latencies.append(out.latency_ms)
                    steps_list.append(out.steps)
                    prompt_tokens_list.append(out.prompt_tokens)
                    completion_tokens_list.append(out.completion_tokens)
                    tokens_list.append(out.total_tokens)
                    costs_list.append(cost_usd)

                c_passed = sum(1 for t in trials if t.passed)
                p_at_k = unbiased_pass_at_k(len(trials), c_passed, k_total)
                p_pow_k = pass_pow_k(len(trials), c_passed, k_total)
                overall_ok = all(t.passed for t in trials)
                overall_hard_ok = all(t.hard_gate_passed for t in trials)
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
                    pass_at_k=p_at_k,
                    pass_pow_k=p_pow_k,
                    latency_ms=round(sum(latencies) / len(latencies), 1),
                    ttft_ms=primary.ttft_ms,
                    steps=round(sum(steps_list) / len(steps_list)),
                    prompt_tokens=round(sum(prompt_tokens_list) / len(prompt_tokens_list)),
                    completion_tokens=round(sum(completion_tokens_list) / len(completion_tokens_list)),
                    total_tokens=round(sum(tokens_list) / len(tokens_list)),
                    total_run_tokens=int(sum(tokens_list)),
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
                    outcome_checks=primary.outcome_checks,
                    sandbox_audit=primary.sandbox_audit,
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
        ci_low, ci_high = wilson_ci_95(passed, total)
        latencies = [r.latency_ms for r in results]
        steps = [r.steps for r in results]
        tokens = [r.total_tokens for r in results]
        run_tokens = [r.total_run_tokens or r.total_tokens for r in results]
        costs = [r.estimated_cost_usd for r in results]

        hard_total = 0
        hard_pass = 0
        sandbox_total = 0
        sandbox_pass = 0
        fail_counts: dict[str, int] = defaultdict(int)
        dim_buckets: dict[str, list[EvalResultRecord]] = defaultdict(list)
        kind_ms: dict[str, float] = defaultdict(float)

        gate_totals: dict[str, int] = defaultdict(int)
        gate_passes: dict[str, int] = defaultdict(int)

        for r in results:
            dim_buckets[r.dimension].append(r)
            if r.failure_category:
                fail_counts[r.failure_category] += 1
            if r.outcome_checks:
                sandbox_total += 1
                if all(oc.passed for oc in r.outcome_checks):
                    sandbox_pass += 1
            for s in r.scores:
                if s.hard_gate:
                    hard_total += 1
                    if s.passed:
                        hard_pass += 1
                for gid, _label, prefixes in _HARD_GATE_CATALOG:
                    if any(s.name == pf or (pf.endswith(":") and s.name.startswith(pf)) for pf in prefixes):
                        gate_totals[gid] += 1
                        if s.passed:
                            gate_passes[gid] += 1
            for sp in r.spans:
                kind_ms[sp.kind] += max(0.0, sp.duration_ms)

        gate_breakdown: list[HardGateBreakdownItem] = []
        for gid, label, _prefixes in _HARD_GATE_CATALOG:
            gt = gate_totals.get(gid, 0)
            gp = gate_passes.get(gid, 0)
            status = "not_tested" if gt == 0 else ("pass" if gp == gt else "fail")
            gate_breakdown.append(HardGateBreakdownItem(id=gid, label=label, status=status, passed=gp, total=gt))

        dim_metrics = []
        for dim, bucket in dim_buckets.items():
            d_pass = round(sum(1 for x in bucket if x.passed) / len(bucket) * 100.0, 1)
            d_lat = round(sum(x.latency_ms for x in bucket) / len(bucket), 1)
            d_tok = round(sum(x.total_tokens for x in bucket) / len(bucket), 1)
            dim_metrics.append({"dimension": dim, "pass_rate": d_pass, "avg_latency_ms": d_lat, "avg_tokens": d_tok})

        total_span_ms = sum(kind_ms.values()) or 1.0
        split_labels = [
            ("llm", "LLM Reasoning"),
            ("tool", "Tools / Sandbox"),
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
            pass_rate_ci_low=ci_low,
            pass_rate_ci_high=ci_high,
            avg_pass_at_k=round(sum(r.pass_at_k for r in results) / total * 100.0, 1),
            avg_pass_pow_k=round(sum(r.pass_pow_k for r in results) / total * 100.0, 1),
            hard_gates_total=hard_total,
            hard_gates_passed=hard_pass,
            hard_gates_all_pass=(hard_pass == hard_total),
            hard_gate_breakdown=gate_breakdown,
            sandbox_cases_total=sandbox_total,
            sandbox_cases_passed=sandbox_pass,
            avg_latency_ms=round(sum(latencies) / total, 1),
            p50_latency_ms=_percentile(latencies, 50),
            p95_latency_ms=_percentile(latencies, 95),
            avg_steps=round(sum(steps) / total, 2),
            avg_tokens=round(sum(tokens) / total, 1),
            total_tokens=int(sum(tokens)),
            total_run_tokens=int(sum(run_tokens)),
            total_cost_usd=round(sum(costs), 6),
            avg_cost_usd=round(sum(costs) / total, 6),
            failure_breakdown=dict(fail_counts),
            dimension_metrics=dim_metrics,
            latency_split=latency_split,
        )
