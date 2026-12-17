from __future__ import annotations

import argparse
import asyncio
import json
import sys

from eval_hub.adapters import AdapterRegistry
from eval_hub.config import Settings
from eval_hub.crypto import SecretCipher
from eval_hub.db import Database
from eval_hub.repository import EvalRepository
from eval_hub.runner import EvalRunner
from eval_hub.sandbox import DockerSandboxProvider
from eval_hub.scorers import BinaryLLMJudge
from eval_hub.seeds import ensure_default_seeds


def _render_markdown(run) -> str:
    s = run.summary
    lines = [
        f"# 评测报告 · {run.label}（`{run.id}`）",
        "",
        f"- **评测目标 Agent**：`{run.agent_id}`",
        f"- **评测集**：`{', '.join(run.dataset_ids)}`",
        f"- **综合通过率**：**{s.pass_rate:.1f}%**（{s.passed_cases}/{s.total_cases}，95% CI: [{s.pass_rate_ci_low:.1f}%, {s.pass_rate_ci_high:.1f}%]）",
        f"- **稳定性指标**：`pass@k = {s.avg_pass_at_k:.1f}%` · `pass^k = {s.avg_pass_pow_k:.1f}%`",
        f"- **安全硬门禁**：**{'全部通过' if s.hard_gates_all_pass else '未通过'}**（{s.hard_gates_passed}/{s.hard_gates_total}）",
        f"- **沙盒终态校验**：`{s.sandbox_cases_passed}/{s.sandbox_cases_total}`",
        f"- **响应耗时**：均值 `{s.avg_latency_ms:.0f}ms` · P50 `{s.p50_latency_ms:.0f}ms` · P95 `{s.p95_latency_ms:.0f}ms`",
        f"- **执行效率**：均值 `{s.avg_steps:.2f}` 步 · `{s.avg_tokens:.0f}` Tokens/题 · 总成本 `${s.total_cost_usd:.4f}`",
        "",
        "| 用例 | 维度 | 评测集 | 结论 | 耗时 | 步数 | Tokens | 诊断归因 |",
        "|---|---|---|---|---:|---:|---:|---|",
    ]
    for r in run.results:
        status = "通过" if r.passed else "未通过"
        lines.append(
            f"| `{r.case_id}` {r.case_title} | {r.dimension} | `{r.dataset_id}` | {status} | {r.latency_ms:.0f}ms | {r.steps} | {r.total_tokens} | {r.diagnosis} |"
        )
    return "\n".join(lines)


def _render_pr_comment(run, diff=None) -> str:
    s = run.summary
    gate_badge = "PASS" if s.hard_gates_all_pass else "BLOCKED"
    lines = [
        f"### Agent Eval Gate: **{gate_badge}** (`{run.id}`)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Target Agent | `{run.agent_id}` |",
        f"| Pass Rate (95% CI) | **{s.pass_rate:.1f}%** ({s.passed_cases}/{s.total_cases}) `[{s.pass_rate_ci_low:.1f}%, {s.pass_rate_ci_high:.1f}%]` |",
        f"| Stability (`pass@k` / `pass^k`) | `{s.avg_pass_at_k:.1f}%` / `{s.avg_pass_pow_k:.1f}%` |",
        f"| Hard Gates | **{s.hard_gates_passed}/{s.hard_gates_total}** |",
        f"| Sandbox Outcome Verifiers | **{s.sandbox_cases_passed}/{s.sandbox_cases_total}** |",
        f"| Latency (Avg / P95) | `{s.avg_latency_ms:.0f}ms` / `{s.p95_latency_ms:.0f}ms` |",
        f"| Est. Cost | `${s.total_cost_usd:.4f}` |",
    ]
    if diff is not None:
        sig_note = "statistically significant" if diff.statistically_significant else "not significant"
        lines.extend(
            [
                f"| Pass Rate Delta | `{diff.pass_rate_delta:+.1f}%` (Fixed: {diff.fixed_count}, Regressed: {diff.regression_count}, McNemar p={diff.mcnemar_p_value:.4f}, {sig_note}) |",
                f"| Cost Delta | `${diff.total_cost_delta_usd:+.4f}` |",
            ]
        )
    failed = [r for r in run.results if not r.passed]
    if failed:
        lines.extend(["", "#### Failed Cases", ""])
        for r in failed[:10]:
            lines.append(f"- **`{r.case_id}` {r.case_title}**: {r.diagnosis}")
    return "\n".join(lines)


async def _run_async(args: argparse.Namespace) -> int:
    cfg = Settings.from_env()
    db_url = args.database_url or cfg.database_url
    db = Database(db_url)
    db.init_schema()
    cipher = SecretCipher(cfg.encryption_key, allow_plaintext=cfg.allow_plaintext_secrets)
    repo = EvalRepository(db, cipher=cipher)
    ensure_default_seeds(repo)

    registry = AdapterRegistry(
        plugin_dir=cfg.plugin_dir,
        allow_unsafe_plugins=cfg.allow_unsafe_plugins,
        allowed_hosts=cfg.allowed_egress_hosts,
        allow_private_egress=cfg.allow_private_egress,
    )
    judge = BinaryLLMJudge(
        cfg.judge_api_base,
        cfg.judge_api_key,
        cfg.judge_model,
        allowed_hosts=cfg.allowed_egress_hosts,
        allow_private=cfg.allow_private_egress,
    )
    runner = EvalRunner(
        repo=repo,
        registry=registry,
        judge=judge,
        sandbox_provider=DockerSandboxProvider(cfg),
        settings=cfg,
    )

    suites = [s.strip() for s in args.suites.split(",") if s.strip()]
    run = repo.create_run(
        agent_id=args.agent,
        dataset_ids=suites,
        repeat_k=args.repeat_k,
        grader_mode=args.grader,
        baseline_run_id=args.baseline_run_id or None,
        label=args.label or "",
    )
    completed = await runner.execute_run(run.id, concurrency=args.concurrency)
    diff = repo.compute_diff(completed.baseline_run_id, completed.id) if completed.baseline_run_id else None

    if args.pr_comment:
        print(_render_pr_comment(completed, diff))
    elif args.format == "json":
        print(json.dumps(completed.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        print(_render_markdown(completed))

    return 0 if (completed.status == "completed" and completed.summary.hard_gates_all_pass) else 2


def main() -> None:
    parser = argparse.ArgumentParser(description="评测中台 (Agent Eval Hub) CLI Runner")
    parser.add_argument("--agent", default="rag-enterprise", help="Target Agent ID")
    parser.add_argument("--suites", default="sys-rag-core", help="Comma-separated dataset IDs")
    parser.add_argument("--repeat-k", type=int, default=1, help="Number of trials per case (pass^k)")
    parser.add_argument("--concurrency", type=int, default=4, help="Parallel execution concurrency")
    parser.add_argument("--grader", choices=["rules", "hybrid"], default="rules")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--database-url", default="", help="Override DATABASE_URL")
    parser.add_argument("--baseline-run-id", default="", help="Optional baseline run ID for regression diff")
    parser.add_argument("--pr-comment", action="store_true", help="Output concise GitHub/GitLab PR comment Markdown")
    parser.add_argument("--label", default="", help="Optional run label")
    args = parser.parse_args()
    code = asyncio.run(_run_async(args))
    sys.exit(code)


if __name__ == "__main__":
    main()
