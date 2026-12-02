from __future__ import annotations

import argparse
import asyncio
import json
import sys

from eval_hub.adapters import AdapterRegistry
from eval_hub.config import Settings
from eval_hub.db import Database
from eval_hub.repository import EvalRepository
from eval_hub.runner import EvalRunner
from eval_hub.scorers import BinaryLLMJudge
from eval_hub.seeds import ensure_default_seeds


def _render_markdown(run) -> str:
    s = run.summary
    lines = [
        f"# Evaluation Report · {run.label} (`{run.id}`)",
        "",
        f"- **Agent**: `{run.agent_id}`",
        f"- **Datasets**: `{', '.join(run.dataset_ids)}`",
        f"- **Pass Rate**: **{s.pass_rate:.1f}%** ({s.passed_cases}/{s.total_cases})",
        f"- **Hard Gates**: **{'PASS' if s.hard_gates_all_pass else 'FAIL'}** ({s.hard_gates_passed}/{s.hard_gates_total})",
        f"- **Latency**: avg `{s.avg_latency_ms:.0f}ms` · P50 `{s.p50_latency_ms:.0f}ms` · P95 `{s.p95_latency_ms:.0f}ms`",
        f"- **Efficiency**: avg `{s.avg_steps:.2f}` steps · `{s.avg_tokens:.0f}` tokens/case",
        "",
        "| Case | Dimension | Dataset | Status | Latency | Steps | Tokens | Diagnosis |",
        "|---|---|---|---|---:|---:|---:|---|",
    ]
    for r in run.results:
        status = "PASS" if r.passed else "FAIL"
        lines.append(
            f"| `{r.case_id}` {r.case_title} | {r.dimension} | `{r.dataset_id}` | {status} | {r.latency_ms:.0f}ms | {r.steps} | {r.total_tokens} | {r.diagnosis} |"
        )
    return "\n".join(lines)


async def _run_async(args: argparse.Namespace) -> int:
    cfg = Settings.from_env()
    db_url = args.database_url or cfg.database_url
    db = Database(db_url)
    db.init_schema()
    repo = EvalRepository(db)
    ensure_default_seeds(repo)

    judge = BinaryLLMJudge(cfg.judge_api_base, cfg.judge_api_key, cfg.judge_model)
    runner = EvalRunner(repo=repo, registry=AdapterRegistry(), judge=judge)

    suites = [s.strip() for s in args.suites.split(",") if s.strip()]
    run = repo.create_run(
        agent_id=args.agent,
        dataset_ids=suites,
        repeat_k=args.repeat_k,
        grader_mode=args.grader,
        label=args.label or "",
    )
    completed = await runner.execute_run(run.id, concurrency=args.concurrency)

    if args.format == "json":
        print(json.dumps(completed.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        print(_render_markdown(completed))

    return 0 if completed.summary.hard_gates_all_pass else 2


def main() -> None:
    parser = argparse.ArgumentParser(description="评测中台 (Agent Eval Hub) CLI Runner")
    parser.add_argument("--agent", default="rag-enterprise", help="Target Agent ID")
    parser.add_argument("--suites", default="sys-rag-core", help="Comma-separated dataset IDs")
    parser.add_argument("--repeat-k", type=int, default=1, help="Number of trials per case (pass^k)")
    parser.add_argument("--concurrency", type=int, default=4, help="Parallel execution concurrency")
    parser.add_argument("--grader", choices=["rules", "hybrid"], default="rules")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--database-url", default="", help="Override DATABASE_URL")
    parser.add_argument("--label", default="", help="Optional run label")
    args = parser.parse_args()
    code = asyncio.run(_run_async(args))
    sys.exit(code)


if __name__ == "__main__":
    main()
