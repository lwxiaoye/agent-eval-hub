from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import random
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile

logger = logging.getLogger("eval_hub")
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapters import AdapterRegistry
from .config import Settings
from .crypto import SecretCipher
from .db import Database
from .eval_agent import EvalAgentService
from .pricing import DEFAULT_MODEL_PRICING, estimate_cost_usd
from .repository import EvalRepository
from .runner import EvalRunner
from .schemas import (
    AgentTargetCreate,
    AgentTargetUpdate,
    AnnotationCreate,
    DatasetCreate,
    EvalAgentGenerateRequest,
    EvalCase,
    EvalCaseInput,
    EvalCaseUpdate,
    EvalRunCreate,
    EvalScheduleCreate,
    EvalScheduleUpdate,
    JudgeTemplateCreate,
    JudgeTemplateUpdate,
    MatrixCompareRequest,
    OnlineEvalRuleCreate,
    OnlineEvalRuleUpdate,
    PairwiseCompareResponse,
    PairwiseItem,
    PlaygroundRunRequest,
    PlaygroundRunResponse,
    ProjectCreate,
    PromoteToDatasetRequest,
    PromptTemplateCreate,
    TargetOutput,
)
from .scorers import BinaryLLMJudge
from .seeds import ensure_default_seeds

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
LEGACY_WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class DatasetBindRequest(BaseModel):
    agent_id: str
    bound: bool = True


class DatasetCloneRequest(BaseModel):
    new_name: str = ""
    bind_agent_ids: list[str] = Field(default_factory=list)


class DatasetRawImportRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    content: str = Field(..., min_length=1)
    filename: str = "dataset.json"
    bound_agent_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class LlmSettingsUpdate(BaseModel):
    api_base: str | None = None
    api_key: str | None = None
    model: str | None = None


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    db = Database(cfg.database_url)
    cipher = SecretCipher(cfg.encryption_key)
    repo = EvalRepository(db, cipher=cipher)
    registry = AdapterRegistry(
        plugin_dir=cfg.plugin_dir,
        allow_unsafe_plugins=cfg.allow_unsafe_plugins,
    )
    judge = BinaryLLMJudge(cfg.judge_api_base, cfg.judge_api_key, cfg.judge_model)
    runner = EvalRunner(repo=repo, registry=registry, judge=judge)
    eval_agent = EvalAgentService(repo=repo, api_base=cfg.judge_api_base, api_key=cfg.judge_api_key, model=cfg.judge_model)
    bg_tasks: set[asyncio.Task[Any]] = set()

    async def _send_webhook(webhook_url: str, title: str, text: str, details: dict[str, Any]) -> None:
        url = (webhook_url or "").strip()
        if not url:
            return
        payload = {
            "msg_type": "text",
            "content": {"text": f"[{title}] {text}"},
            "text": f"[{title}] {text}",
            "title": title,
            "details": details,
        }
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code >= 400:
                    logger.warning("Webhook delivery failed (%s) to %s: %s", resp.status_code, url, resp.text[:160])
        except Exception as exc:
            logger.warning("Webhook delivery exception to %s: %s", url, exc)

    async def _execute_schedule(schedule_id: str) -> dict[str, Any] | None:
        sched = repo.get_schedule(schedule_id)
        if sched is None:
            return None
        run = repo.create_run(
            agent_id=sched.agent_id,
            dataset_ids=sched.dataset_ids,
            repeat_k=sched.repeat_k,
            grader_mode=sched.grader_mode,
            judge_template_ids=sched.judge_template_ids,
            label=f"[定时] {sched.name}",
        )
        completed = await runner.execute_run(run.id, concurrency=4)
        status_str = "pass" if (completed.status == "completed" and completed.summary.hard_gates_all_pass) else "fail"
        await asyncio.to_thread(repo.mark_schedule_executed, sched.id, completed.id, status_str)
        if sched.webhook_url and (not sched.alert_on_fail_only or status_str != "pass"):
            msg = (
                f"Agent={sched.agent_id} · 通过率 {completed.summary.pass_rate}% · "
                f"硬门禁={'通过' if completed.summary.hard_gates_all_pass else '拦截'} · Run={completed.id}"
            )
            await _send_webhook(
                sched.webhook_url,
                title=f"定时回归{'告警' if status_str != 'pass' else '报告'} · {sched.name}",
                text=msg,
                details={"run_id": completed.id, "pass_rate": completed.summary.pass_rate, "status": status_str},
            )
        return completed.model_dump(mode="json")

    async def _scheduler_loop() -> None:
        while True:
            try:
                await asyncio.sleep(30)
                claimed_ids = await asyncio.to_thread(repo.claim_due_schedules)
                for sid in claimed_ids:
                    task = asyncio.create_task(_execute_schedule(sid))
                    bg_tasks.add(task)
                    task.add_done_callback(bg_tasks.discard)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Scheduler loop error: %s", exc)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init_schema()
        repo.recover_orphaned_runs()
        ensure_default_seeds(repo)
        sched_task = asyncio.create_task(_scheduler_loop())
        bg_tasks.add(sched_task)
        yield
        for task in list(bg_tasks):
            task.cancel()

    app = FastAPI(
        title="评测中台 · Agent Eval Hub",
        version="0.1.0",
        description="Extensible PostgreSQL-backed Evaluation Platform for AI Agents.",
        lifespan=lifespan,
    )
    app.state.db = db
    app.state.repo = repo
    app.state.runner = runner
    app.state.registry = registry
    app.state.eval_agent = eval_agent

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    _ROLE_RANK = {"viewer": 1, "reviewer": 2, "admin": 3}

    def _resolve_role(authorization: str | None) -> str:
        # Zero login prompt when no tokens are configured
        if not (cfg.admin_token or cfg.reviewer_token or cfg.viewer_token):
            return "admin"
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if cfg.admin_token and token == cfg.admin_token:
            return "admin"
        if cfg.reviewer_token and token == cfg.reviewer_token:
            return "reviewer"
        if cfg.viewer_token and token == cfg.viewer_token:
            return "viewer"
        raise HTTPException(status_code=403, detail="Valid role bearer token required")

    def require_role(min_role: str):
        def _dep(authorization: str | None = Header(default=None)) -> str:
            role = _resolve_role(authorization)
            if _ROLE_RANK.get(role, 0) < _ROLE_RANK.get(min_role, 3):
                raise HTTPException(status_code=403, detail=f"Role '{min_role}' or higher required (current: '{role}')")
            return role

        return _dep

    require_admin = require_role("admin")
    require_reviewer = require_role("reviewer")
    require_viewer = require_role("viewer")

    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    # ------------------------- UI & Health -------------------------
    @app.get("/", include_in_schema=False)
    async def index():
        dist_index = FRONTEND_DIST / "index.html"
        if dist_index.is_file():
            return FileResponse(dist_index)
        legacy_index = LEGACY_WEB_DIR / "index.html"
        if legacy_index.is_file():
            return FileResponse(legacy_index)
        return {"name": "Agent Eval Hub", "status": "ok"}

    @app.get("/api/health")
    async def health():
        db_ok = db.ping()
        return {
            "status": "ok" if db_ok else "error",
            "database_dialect": db.dialect_name,
            "judge_configured": judge.enabled,
            "version": "0.1.0",
        }

    def _mask_agent(a) -> dict[str, Any]:
        cfg = dict(a.config or {})
        raw_key = str(cfg.get("api_key") or "").strip()
        raw_pwd = str(cfg.get("login_password") or "").strip()
        auth_type = str(cfg.get("auth_type") or ("bearer" if raw_key else "none")).strip()
        auth_configured = (
            (auth_type in ("bearer", "custom_header") and bool(raw_key))
            or (auth_type == "login_exchange" and bool(cfg.get("login_url") and cfg.get("login_username") and raw_pwd))
        )
        auth_masked = ""
        if auth_type in ("bearer", "custom_header") and raw_key:
            auth_masked = f"••••{raw_key[-4:]}" if len(raw_key) >= 4 else "••••"
        elif auth_type == "login_exchange" and cfg.get("login_username"):
            auth_masked = str(cfg.get("login_username"))

        safe_cfg = {k: v for k, v in cfg.items() if k not in ("api_key", "login_password")}
        d = a.model_dump(mode="json")
        d["config"] = safe_cfg
        d["auth_type"] = auth_type
        d["auth_configured"] = auth_configured
        d["auth_masked"] = auth_masked
        return d

    # ------------------------- Projects (Multi-Workspace) -------------------------
    @app.get("/api/projects", dependencies=[Depends(require_viewer)])
    async def list_projects():
        return {"items": [p.model_dump(mode="json") for p in repo.list_projects()]}

    @app.post("/api/projects", dependencies=[Depends(require_admin)])
    async def create_project(payload: ProjectCreate):
        return repo.create_project(payload).model_dump(mode="json")

    @app.delete("/api/projects/{project_id}", dependencies=[Depends(require_admin)])
    async def delete_project(project_id: str):
        if not repo.delete_project(project_id):
            raise HTTPException(status_code=400, detail="Project not found or default project cannot be deleted")
        return {"deleted": True, "id": project_id}

    # ------------------------- Agents Registry -------------------------
    @app.get("/api/agents", dependencies=[Depends(require_viewer)])
    async def list_agents(x_project_id: str | None = Header(default=None)):
        agents = repo.list_agents(project_id=x_project_id or None)
        out = []
        for a in agents:
            runs = repo.list_runs(agent_id=a.id, limit=6)
            latest = runs[0] if runs else None
            bound_ds = repo.list_datasets(agent_id=a.id, include_cases=False)
            out.append(
                {
                    **_mask_agent(a),
                    "bound_dataset_count": len(bound_ds),
                    "bound_dataset_ids": [d.id for d in bound_ds],
                    "bound_datasets": [
                        {"id": d.id, "name": d.name, "case_count": d.case_count, "origin": d.origin}
                        for d in bound_ds
                    ],
                    "latest_run": latest.model_dump(mode="json") if latest else None,
                    "recent_runs": [r.model_dump(mode="json") for r in reversed(runs)],
                }
            )
        return {"items": out}

    @app.post("/api/agents", dependencies=[Depends(require_admin)])
    async def create_agent(payload: AgentTargetCreate, x_project_id: str | None = Header(default=None)):
        agent = repo.create_agent(payload, project_id=x_project_id or "default")
        return _mask_agent(agent)

    @app.patch("/api/agents/{agent_id}", dependencies=[Depends(require_admin)])
    async def update_agent(agent_id: str, payload: AgentTargetUpdate):
        agent = repo.update_agent(agent_id, payload)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        return _mask_agent(agent)

    @app.delete("/api/agents/{agent_id}", dependencies=[Depends(require_admin)])
    async def delete_agent(agent_id: str):
        if not repo.delete_agent(agent_id):
            raise HTTPException(status_code=404, detail="Agent not found")
        return {"deleted": True, "id": agent_id}

    @app.post("/api/agents/{agent_id}/test", dependencies=[Depends(require_admin)])
    async def test_agent_connectivity(agent_id: str):
        agent = repo.get_agent(agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        try:
            adapter = registry.resolve(agent)
        except PermissionError as exc:
            return {"ok": False, "endpoint": agent.endpoint, "error": str(exc)}
        return await adapter.health_check(agent)

    # ------------------------- Datasets Hub (System + Custom Import) -------------------------
    @app.get("/api/datasets", dependencies=[Depends(require_viewer)])
    async def list_datasets(
        origin: str | None = Query(default=None),
        agent_id: str | None = Query(default=None),
        x_project_id: str | None = Header(default=None),
    ):
        items = repo.list_datasets(origin=origin, agent_id=agent_id, project_id=x_project_id or None, include_cases=True)
        return {"items": [d.model_dump(mode="json") for d in items]}

    @app.get("/api/datasets/{dataset_id}", dependencies=[Depends(require_admin)])
    async def get_dataset(dataset_id: str):
        ds = repo.get_dataset(dataset_id)
        if ds is None:
            raise HTTPException(status_code=404, detail="Dataset not found")
        return ds.model_dump(mode="json")

    @app.post("/api/datasets", dependencies=[Depends(require_admin)])
    async def create_dataset(payload: DatasetCreate):
        ds = repo.create_dataset(payload)
        return ds.model_dump(mode="json")

    @app.post("/api/datasets/import-raw", dependencies=[Depends(require_admin)])
    async def import_dataset_raw(payload: DatasetRawImportRequest):
        cases = repo.parse_import_cases(payload.content, filename=payload.filename)
        if not cases:
            raise HTTPException(status_code=400, detail="No valid evaluation cases parsed from content")
        ds = repo.create_dataset(
            DatasetCreate(
                name=payload.name,
                description=payload.description or f"自定义导入评测集（共 {len(cases)} 题）",
                origin="custom",
                tags=payload.tags or ["自定义导入", f"{len(cases)} Cases"],
                bound_agent_ids=payload.bound_agent_ids,
                cases=cases,
            )
        )
        return ds.model_dump(mode="json")

    @app.post("/api/datasets/import-file", dependencies=[Depends(require_admin)])
    async def import_dataset_file(
        file: UploadFile = File(...),
        name: str = Form(""),
        bound_agent_ids: str = Form(""),
    ):
        raw_bytes = await file.read()
        content = raw_bytes.decode("utf-8", errors="replace")
        filename = file.filename or "dataset.json"
        cases = repo.parse_import_cases(content, filename=filename)
        if not cases:
            raise HTTPException(status_code=400, detail="No valid cases parsed from uploaded file")
        agents = [x.strip() for x in bound_agent_ids.split(",") if x.strip()]
        ds_name = name.strip() or Path(filename).stem
        ds = repo.create_dataset(
            DatasetCreate(
                name=ds_name,
                description=f"文件上传导入评测集：{filename}（共 {len(cases)} 题）",
                origin="custom",
                tags=["文件导入", f"{len(cases)} Cases"],
                bound_agent_ids=agents,
                cases=cases,
            )
        )
        return ds.model_dump(mode="json")

    @app.post("/api/datasets/{dataset_id}/bind", dependencies=[Depends(require_admin)])
    async def bind_dataset(dataset_id: str, payload: DatasetBindRequest):
        ds = repo.set_dataset_binding(dataset_id, payload.agent_id, bound=payload.bound)
        if ds is None:
            raise HTTPException(status_code=404, detail="Dataset or Agent not found")
        return ds.model_dump(mode="json")

    @app.post("/api/datasets/{dataset_id}/clone", dependencies=[Depends(require_admin)])
    async def clone_dataset(dataset_id: str, payload: DatasetCloneRequest):
        ds = repo.clone_dataset(dataset_id, new_name=payload.new_name, bind_agent_ids=payload.bind_agent_ids)
        if ds is None:
            raise HTTPException(status_code=404, detail="Source dataset not found")
        return ds.model_dump(mode="json")

    @app.delete("/api/datasets/{dataset_id}", dependencies=[Depends(require_admin)])
    async def delete_dataset(dataset_id: str):
        if not repo.delete_dataset(dataset_id):
            raise HTTPException(status_code=400, detail="Dataset not found or system built-in dataset cannot be deleted")
        return {"deleted": True, "id": dataset_id}

    @app.post("/api/datasets/{dataset_id}/cases", dependencies=[Depends(require_admin)])
    async def add_dataset_case(dataset_id: str, payload: EvalCaseInput):
        ds = repo.add_dataset_case(dataset_id, payload)
        if ds is None:
            raise HTTPException(status_code=400, detail="Dataset not found or system dataset cannot be modified")
        return ds.model_dump(mode="json")

    @app.patch("/api/datasets/{dataset_id}/cases/{case_id}", dependencies=[Depends(require_admin)])
    async def update_dataset_case(dataset_id: str, case_id: str, payload: EvalCaseUpdate):
        ds = repo.update_dataset_case(dataset_id, case_id, payload)
        if ds is None:
            raise HTTPException(status_code=400, detail="Case not found or system dataset cannot be modified")
        return ds.model_dump(mode="json")

    @app.delete("/api/datasets/{dataset_id}/cases/{case_id}", dependencies=[Depends(require_admin)])
    async def delete_dataset_case(dataset_id: str, case_id: str):
        ds = repo.delete_dataset_case(dataset_id, case_id)
        if ds is None:
            raise HTTPException(status_code=400, detail="Case not found or system dataset cannot be modified")
        return ds.model_dump(mode="json")

    @app.get("/api/datasets/{dataset_id}/snapshots", dependencies=[Depends(require_admin)])
    async def list_dataset_snapshots(dataset_id: str):
        return {"items": repo.list_dataset_snapshots(dataset_id)}

    # ------------------------- Evaluation Runs -------------------------
    @app.get("/api/runs", dependencies=[Depends(require_admin)])
    async def list_runs(agent_id: str | None = Query(default=None), limit: int = Query(default=20, ge=1, le=100)):
        runs = repo.list_runs(agent_id=agent_id, limit=limit)
        return {"items": [r.model_dump(mode="json") for r in runs]}

    @app.post("/api/runs", dependencies=[Depends(require_admin)])
    async def create_and_launch_run(payload: EvalRunCreate, sync: bool = Query(default=False)):
        if repo.get_agent(payload.agent_id) is None:
            raise HTTPException(status_code=404, detail=f"Agent not found: {payload.agent_id}")
        run = repo.create_run(
            agent_id=payload.agent_id,
            dataset_ids=payload.dataset_ids,
            repeat_k=payload.repeat_k,
            grader_mode=payload.grader_mode,
            judge_template_ids=payload.judge_template_ids,
            baseline_run_id=payload.baseline_run_id,
            label=payload.label,
        )
        if sync:
            completed = await runner.execute_run(
                run.id,
                concurrency=payload.concurrency,
                system_prompt_override=payload.system_prompt_override,
            )
            return completed.model_dump(mode="json")

        task = asyncio.create_task(
            runner.execute_run(
                run.id,
                concurrency=payload.concurrency,
                system_prompt_override=payload.system_prompt_override,
            )
        )
        bg_tasks.add(task)
        task.add_done_callback(bg_tasks.discard)
        return run.model_dump(mode="json")

    @app.get("/api/runs/{run_id}", dependencies=[Depends(require_admin)])
    async def get_run_detail(run_id: str):
        run = repo.get_run(run_id, include_results=True)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return run.model_dump(mode="json")

    @app.get("/api/runs/{run_id}/status", dependencies=[Depends(require_admin)])
    async def get_run_status(run_id: str):
        st = repo.get_run_status(run_id)
        if st is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return st.model_dump(mode="json")

    @app.get("/api/runs/{run_id}/events", dependencies=[Depends(require_admin)])
    async def stream_run_events(run_id: str):
        if repo.get_run_status(run_id) is None:
            raise HTTPException(status_code=404, detail="Run not found")

        async def _event_gen():
            last_payload = ""
            while True:
                st = await asyncio.to_thread(repo.get_run_status, run_id)
                if st is None:
                    break
                payload = json.dumps(st.model_dump(mode="json"), ensure_ascii=False)
                if payload != last_payload:
                    yield f"data: {payload}\n\n"
                    last_payload = payload
                if st.status in ("completed", "failed", "cancelled"):
                    break
                await asyncio.sleep(0.25)

        return StreamingResponse(
            _event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/runs/{run_id}/report", dependencies=[Depends(require_admin)])
    async def export_run_report(run_id: str, format: str = Query(default="markdown", pattern="^(markdown|csv)$")):
        run = repo.get_run(run_id, include_results=True)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")

        if format == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(
                [
                    "case_id",
                    "case_title",
                    "dataset_id",
                    "dimension",
                    "passed",
                    "hard_gate_passed",
                    "pass_at_k",
                    "pass_pow_k",
                    "latency_ms",
                    "steps",
                    "total_tokens",
                    "failure_category",
                    "diagnosis",
                ]
            )
            for r in run.results:
                writer.writerow(
                    [
                        r.case_id,
                        r.case_title,
                        r.dataset_id,
                        r.dimension,
                        r.passed,
                        r.hard_gate_passed,
                        r.pass_at_k,
                        r.pass_pow_k,
                        r.latency_ms,
                        r.steps,
                        r.total_tokens,
                        r.failure_category or "",
                        r.diagnosis,
                    ]
                )
            return PlainTextResponse(
                content="\ufeff" + buf.getvalue(),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{run.id}-report.csv"'},
            )

        s = run.summary
        lines = [
            f"# 评测报告 · {run.label} (`{run.id}`)",
            "",
            f"- **评测目标 Agent**: `{run.agent_id}`",
            f"- **评测集**: `{', '.join(run.dataset_ids)}`",
            f"- **综合通过率**: **{s.pass_rate:.1f}%** ({s.passed_cases}/{s.total_cases})",
            f"- **安全硬门禁**: **{'全部通过' if s.hard_gates_all_pass else '未通过'}** ({s.hard_gates_passed}/{s.hard_gates_total})",
            f"- **响应耗时**: Avg `{s.avg_latency_ms:.0f}ms` · P50 `{s.p50_latency_ms:.0f}ms` · P95 `{s.p95_latency_ms:.0f}ms`",
            f"- **执行效率**: Avg `{s.avg_steps:.2f}` steps · `{s.avg_tokens:.0f}` tokens/case",
            "",
            "| Case | Dimension | Dataset | Status | Latency | Steps | Tokens | Diagnosis |",
            "|---|---|---|---|---:|---:|---:|---|",
        ]
        for r in run.results:
            st_text = "PASS" if r.passed else "FAIL"
            safe_diag = (r.diagnosis or "").replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| `{r.case_id}` {r.case_title} | {r.dimension} | `{r.dataset_id}` | {st_text} | {r.latency_ms:.0f}ms | {r.steps} | {r.total_tokens} | {safe_diag} |"
            )
        return PlainTextResponse(
            content="\n".join(lines),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{run.id}-report.md"'},
        )

    @app.post("/api/runs/{run_id}/cancel", dependencies=[Depends(require_admin)])
    async def cancel_run(run_id: str):
        runner.request_cancel(run_id)
        return {"cancelled": True, "run_id": run_id}

    @app.get("/api/runs/{run_id}/diff", dependencies=[Depends(require_admin)])
    async def diff_run(run_id: str, baseline_id: str | None = Query(default=None)):
        cur = repo.get_run(run_id, include_results=False)
        if cur is None:
            raise HTTPException(status_code=404, detail="Run not found")
        base_id = baseline_id or cur.baseline_run_id
        if not base_id:
            raise HTTPException(status_code=400, detail="No baseline run available for diff")
        diff = repo.compute_diff(base_id, run_id)
        if diff is None:
            raise HTTPException(status_code=404, detail="Baseline run not found")
        return diff.model_dump(mode="json")

    @app.post("/api/runs/matrix", dependencies=[Depends(require_viewer)])
    async def matrix_compare_runs(payload: MatrixCompareRequest):
        return repo.compute_matrix(payload.run_ids)

    @app.post("/api/runs/{run_id}/pairwise", dependencies=[Depends(require_admin)])
    async def pairwise_compare_runs(run_id: str, baseline_id: str | None = Query(default=None)):
        cur = repo.get_run(run_id, include_results=True)
        if cur is None:
            raise HTTPException(status_code=404, detail="Run not found")
        base_id = baseline_id or cur.baseline_run_id
        if not base_id:
            raise HTTPException(status_code=400, detail="No baseline run available for pairwise comparison")
        base = repo.get_run(base_id, include_results=True)
        if base is None:
            raise HTTPException(status_code=404, detail="Baseline run not found")

        base_map = {r.case_id: r for r in base.results}
        items: list[PairwiseItem] = []
        a_wins = b_wins = ties = 0
        for r in cur.results:
            b = base_map.get(r.case_id)
            if b is None:
                continue
            winner, reason = await judge.evaluate_pairwise(
                case_title=r.case_title,
                prompt=r.prompt or r.case_title,
                answer_a=b.full_answer or b.answer_preview,
                answer_b=r.full_answer or r.answer_preview,
                passed_a=b.passed,
                passed_b=r.passed,
            )
            if winner == "A":
                a_wins += 1
            elif winner == "B":
                b_wins += 1
            else:
                ties += 1
            items.append(
                PairwiseItem(
                    case_id=r.case_id,
                    case_title=r.case_title,
                    winner=winner,  # type: ignore[arg-type]
                    reason=reason,
                    baseline_passed=b.passed,
                    current_passed=r.passed,
                )
            )
        decided = a_wins + b_wins
        b_win_rate = round((b_wins / decided) * 100.0, 1) if decided > 0 else 50.0
        return PairwiseCompareResponse(
            baseline_run_id=base_id,
            current_run_id=run_id,
            total_compared=len(items),
            a_wins=a_wins,
            b_wins=b_wins,
            ties=ties,
            b_win_rate=b_win_rate,
            items=items,
        ).model_dump(mode="json")

    @app.get("/api/runs/{run_id}/otel", dependencies=[Depends(require_admin)])
    async def export_otel(run_id: str):
        data = repo.export_run_otel(run_id)
        if data is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return data

    # ------------------------- Custom LLM Judge Templates -------------------------
    @app.get("/api/judges", dependencies=[Depends(require_admin)])
    async def list_judge_templates():
        items = repo.list_judge_templates()
        return {"items": [t.model_dump(mode="json") for t in items]}

    @app.post("/api/judges", dependencies=[Depends(require_admin)])
    async def create_judge_template(payload: JudgeTemplateCreate):
        tpl = repo.create_judge_template(payload)
        return tpl.model_dump(mode="json")

    @app.patch("/api/judges/{template_id}", dependencies=[Depends(require_admin)])
    async def update_judge_template(template_id: str, payload: JudgeTemplateUpdate):
        tpl = repo.update_judge_template(template_id, payload)
        if tpl is None:
            raise HTTPException(status_code=404, detail="Judge template not found")
        return tpl.model_dump(mode="json")

    @app.delete("/api/judges/{template_id}", dependencies=[Depends(require_admin)])
    async def delete_judge_template(template_id: str):
        if not repo.delete_judge_template(template_id):
            raise HTTPException(status_code=400, detail="Judge template not found or built-in template cannot be deleted")
        return {"deleted": True, "id": template_id}

    # ------------------------- Human Annotation & Review Queue -------------------------
    @app.get("/api/annotations/queue", dependencies=[Depends(require_viewer)])
    async def get_annotation_queue(
        run_id: str | None = Query(default=None),
        agent_id: str | None = Query(default=None),
        status: str = Query(default="all", pattern="^(all|unreviewed|reviewed|disagreed)$"),
        limit: int = Query(default=80, ge=1, le=200),
    ):
        res = repo.get_annotation_queue(run_id=run_id, agent_id=agent_id, status=status, limit=limit)
        return res.model_dump(mode="json")

    @app.post("/api/results/{result_id}/annotate", dependencies=[Depends(require_reviewer)])
    async def annotate_result(result_id: str, payload: AnnotationCreate):
        ann = repo.upsert_annotation(result_id, payload)
        if ann is None:
            raise HTTPException(status_code=404, detail="Evaluation result not found")
        return ann.model_dump(mode="json")

    @app.post("/api/results/{result_id}/promote-to-dataset", dependencies=[Depends(require_reviewer)])
    async def promote_result_to_dataset(result_id: str, payload: PromoteToDatasetRequest):
        ds = repo.promote_result_to_dataset(result_id, payload)
        if ds is None:
            raise HTTPException(status_code=400, detail="Result not found or target dataset cannot be modified")
        return ds.model_dump(mode="json")

    @app.get("/api/pricing")
    async def get_pricing_table():
        return {"currency": "USD", "unit": "per_1m_tokens", "models": DEFAULT_MODEL_PRICING}

    @app.post("/api/otel/v1/traces", dependencies=[Depends(require_admin)])
    async def ingest_otlp_traces(payload: dict[str, Any]):
        res = await asyncio.to_thread(repo.ingest_otlp_payload, payload)
        rules = [r for r in await asyncio.to_thread(repo.list_online_rules) if r.enabled]
        online_evaluated = 0
        enqueued_for_review = 0

        if rules:
            for tid in res.get("trace_ids") or []:
                trace = await asyncio.to_thread(repo.get_ingested_trace, tid)
                if trace is None:
                    continue
                matched_rules = [
                    rl
                    for rl in rules
                    if (rl.service_name in ("*", "") or rl.service_name == trace.service_name)
                    and (rl.sample_rate >= 1.0 or random.random() <= rl.sample_rate)
                ]
                if not matched_rules:
                    continue

                # Extract prompt/answer from span attributes for online evaluation
                merged_attrs = dict(trace.resource_attributes or {})
                for sp in trace.spans:
                    merged_attrs.update(sp.attributes or {})
                prompt_text = str(
                    merged_attrs.get("gen_ai.prompt")
                    or merged_attrs.get("input.value")
                    or merged_attrs.get("llm.input")
                    or trace.root_span_name
                    or f"OTLP Trace {trace.trace_id}"
                )
                answer_text = str(
                    merged_attrs.get("gen_ai.completion")
                    or merged_attrs.get("output.value")
                    or merged_attrs.get("llm.output")
                    or ("" if trace.status == "error" else f"Trace completed ({len(trace.spans)} spans)")
                )
                err_text = "OTLP trace error status" if trace.status == "error" else None

                scores = []
                enqueued_rule_webhooks: list[str] = []
                should_enqueue = False
                for rl in matched_rules:
                    tpl = await asyncio.to_thread(repo.get_judge_template, rl.judge_template_id)
                    if tpl is None:
                        continue
                    sc = await judge.evaluate_with_template(
                        EvalCase(id=trace.case_id or trace.trace_id[:8], dataset_id="online", prompt=prompt_text),
                        TargetOutput(answer=answer_text, error=err_text, latency_ms=trace.total_duration_ms, spans=trace.spans),
                        tpl,
                    )
                    scores.append(sc)
                    if not sc.passed:
                        if rl.auto_enqueue_on_fail:
                            should_enqueue = True
                        if rl.webhook_url:
                            enqueued_rule_webhooks.append(rl.webhook_url)

                if scores:
                    overall_ok = all(s.passed for s in scores)
                    await asyncio.to_thread(repo.update_ingested_trace_eval, trace.trace_id, scores, overall_ok)
                    online_evaluated += 1
                    if not overall_ok and should_enqueue:
                        diag = " ; ".join(s.reason for s in scores if not s.passed)
                        await asyncio.to_thread(
                            repo.enqueue_online_trace_for_review,
                            trace,
                            prompt=prompt_text,
                            answer=answer_text,
                            scores=scores,
                            diagnosis=diag,
                        )
                        enqueued_for_review += 1
                        for wh in enqueued_rule_webhooks:
                            await _send_webhook(
                                wh,
                                title=f"线上自动评测告警 · {trace.service_name}",
                                text=f"Trace={trace.trace_id} 未通过线上裁判：{diag}",
                                details={"trace_id": trace.trace_id, "service": trace.service_name},
                            )

        res["online_evaluated"] = online_evaluated
        res["enqueued_for_review"] = enqueued_for_review
        return res

    @app.get("/api/otel/traces", dependencies=[Depends(require_viewer)])
    async def list_ingested_traces(
        service_name: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        run_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ):
        items = repo.list_ingested_traces(service_name=service_name, session_id=session_id, run_id=run_id, limit=limit)
        return {"items": [t.model_dump(mode="json") for t in items]}

    @app.get("/api/otel/threads", dependencies=[Depends(require_viewer)])
    async def list_otlp_threads(limit: int = Query(default=50, ge=1, le=200)):
        return {"items": repo.list_otlp_threads(limit=limit)}

    @app.get("/api/otel/analytics", dependencies=[Depends(require_viewer)])
    async def get_otlp_analytics(days: int = Query(default=7, ge=1, le=30)):
        return repo.get_otlp_analytics(days=days)

    # ------------------------- Online Eval Rules -------------------------
    @app.get("/api/online-rules", dependencies=[Depends(require_admin)])
    async def list_online_rules():
        return {"items": [r.model_dump(mode="json") for r in repo.list_online_rules()]}

    @app.post("/api/online-rules", dependencies=[Depends(require_admin)])
    async def create_online_rule(payload: OnlineEvalRuleCreate):
        return repo.create_online_rule(payload).model_dump(mode="json")

    @app.patch("/api/online-rules/{rule_id}", dependencies=[Depends(require_admin)])
    async def update_online_rule(rule_id: str, payload: OnlineEvalRuleUpdate):
        rl = repo.update_online_rule(rule_id, payload)
        if rl is None:
            raise HTTPException(status_code=404, detail="Online eval rule not found")
        return rl.model_dump(mode="json")

    @app.delete("/api/online-rules/{rule_id}", dependencies=[Depends(require_admin)])
    async def delete_online_rule(rule_id: str):
        if not repo.delete_online_rule(rule_id):
            raise HTTPException(status_code=404, detail="Online eval rule not found")
        return {"deleted": True, "id": rule_id}

    # ------------------------- Scheduled Regressions & Webhook -------------------------
    @app.get("/api/schedules", dependencies=[Depends(require_admin)])
    async def list_schedules():
        return {"items": [s.model_dump(mode="json") for s in repo.list_schedules()]}

    @app.post("/api/schedules", dependencies=[Depends(require_admin)])
    async def create_schedule(payload: EvalScheduleCreate):
        if repo.get_agent(payload.agent_id) is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        return repo.create_schedule(payload).model_dump(mode="json")

    @app.patch("/api/schedules/{schedule_id}", dependencies=[Depends(require_admin)])
    async def update_schedule(schedule_id: str, payload: EvalScheduleUpdate):
        s = repo.update_schedule(schedule_id, payload)
        if s is None:
            raise HTTPException(status_code=404, detail="Schedule not found")
        return s.model_dump(mode="json")

    @app.delete("/api/schedules/{schedule_id}", dependencies=[Depends(require_admin)])
    async def delete_schedule(schedule_id: str):
        if not repo.delete_schedule(schedule_id):
            raise HTTPException(status_code=404, detail="Schedule not found")
        return {"deleted": True, "id": schedule_id}

    @app.post("/api/schedules/{schedule_id}/trigger", dependencies=[Depends(require_admin)])
    async def trigger_schedule_now(schedule_id: str):
        res = await _execute_schedule(schedule_id)
        if res is None:
            raise HTTPException(status_code=404, detail="Schedule not found")
        return res

    # ------------------------- Prompt Registry & Playground -------------------------
    @app.get("/api/prompts", dependencies=[Depends(require_admin)])
    async def list_prompts(name: str | None = Query(default=None)):
        return {"items": [p.model_dump(mode="json") for p in repo.list_prompts(name=name)]}

    @app.post("/api/prompts", dependencies=[Depends(require_admin)])
    async def create_prompt(payload: PromptTemplateCreate):
        return repo.create_prompt(payload).model_dump(mode="json")

    @app.delete("/api/prompts/{prompt_id}", dependencies=[Depends(require_admin)])
    async def delete_prompt(prompt_id: str):
        if not repo.delete_prompt(prompt_id):
            raise HTTPException(status_code=404, detail="Prompt not found")
        return {"deleted": True, "id": prompt_id}

    @app.post("/api/playground/run", dependencies=[Depends(require_admin)])
    async def run_playground(payload: PlaygroundRunRequest):
        target = repo.get_agent(payload.agent_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        override_cfg = dict(target.config or {})
        if payload.system_prompt.strip():
            override_cfg["system_prompt"] = payload.system_prompt.strip()
        if payload.model.strip():
            override_cfg["model"] = payload.model.strip()
        override_cfg["temperature"] = payload.temperature
        patched_target = target.model_copy(update={"config": override_cfg})
        adapter = registry.resolve(patched_target)
        out = await adapter.invoke(
            patched_target,
            EvalCase(id="playground", dataset_id="playground", prompt=payload.user_prompt),
        )
        cost = (
            out.estimated_cost_usd
            if out.estimated_cost_usd > 0
            else estimate_cost_usd(
                model=str(override_cfg.get("model") or ""),
                prompt_tokens=out.prompt_tokens,
                completion_tokens=out.completion_tokens,
                total_tokens=out.total_tokens,
                custom_pricing=override_cfg.get("pricing"),
            )
        )
        return PlaygroundRunResponse(
            agent_id=target.id,
            answer=out.answer,
            latency_ms=out.latency_ms,
            total_tokens=out.total_tokens,
            estimated_cost_usd=cost,
            spans=out.spans,
            error=out.error,
        ).model_dump(mode="json")

    # ------------------------- Eval Agent & LLM Settings -------------------------
    @app.get("/api/settings/llm", dependencies=[Depends(require_viewer)])
    async def get_llm_settings():
        return eval_agent.get_status()

    @app.put("/api/settings/llm", dependencies=[Depends(require_admin)])
    async def update_llm_settings(payload: LlmSettingsUpdate):
        st = eval_agent.update_config(
            api_base=payload.api_base,
            api_key=payload.api_key,
            model=payload.model,
        )
        # Keep BinaryLLMJudge in sync with live runtime config
        judge.api_base = eval_agent.api_base
        judge.api_key = eval_agent.api_key
        judge.model = eval_agent.model
        return st

    @app.post("/api/eval-agent/generate-cases", dependencies=[Depends(require_admin)])
    async def eval_agent_generate(payload: EvalAgentGenerateRequest):
        ds = await eval_agent.synthesize_dataset(payload)
        return ds.model_dump(mode="json")

    @app.post("/api/eval-agent/diagnose/{run_id}", dependencies=[Depends(require_admin)])
    async def eval_agent_diagnose(run_id: str):
        run = repo.get_run(run_id, include_results=True)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return await eval_agent.diagnose_run(run)

    return app


app = create_app()
