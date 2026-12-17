from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import random
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapters import AdapterRegistry
from .config import Settings
from .crypto import SecretCipher, SecretDecryptionError, SecretEncryptionRequiredError
from .db import Database
from .eval_agent import EvalAgentService
from .pricing import DEFAULT_MODEL_PRICING, estimate_cost_usd
from .repos._helpers import _case_key
from .repository import EvalRepository
from .runner import EvalRunner
from .sandbox import BaseSandboxProvider, DockerSandboxProvider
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
    JudgeCalibrationExample,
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
from .security import SSRFBlockedError, make_ssrf_safe_client, sanitize_csv_cell, validate_outbound_url
from .seeds import ensure_default_seeds
from .stats import exact_binomial_two_sided_p

logger = logging.getLogger("eval_hub")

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


def create_app(
    settings: Settings | None = None,
    *,
    sandbox_provider: BaseSandboxProvider | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    db = Database(cfg.database_url)
    cipher = SecretCipher(cfg.encryption_key, allow_plaintext=cfg.allow_plaintext_secrets)
    repo = EvalRepository(db, cipher=cipher)
    registry = AdapterRegistry(
        plugin_dir=cfg.plugin_dir,
        allow_unsafe_plugins=cfg.allow_unsafe_plugins,
        allowed_hosts=cfg.allowed_egress_hosts,
        allow_private_egress=cfg.allow_private_egress,
    )
    sb_provider = sandbox_provider or DockerSandboxProvider(cfg)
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
        sandbox_provider=sb_provider,
        settings=cfg,
    )
    eval_agent = EvalAgentService(
        repo=repo,
        api_base=cfg.judge_api_base,
        api_key=cfg.judge_api_key,
        model=cfg.judge_model,
        allowed_hosts=cfg.allowed_egress_hosts,
        allow_private=cfg.allow_private_egress,
    )
    bg_tasks: set[asyncio.Task[Any]] = set()
    sse_tickets: dict[str, tuple[str, float]] = {}  # ticket -> (role, expiry_ts)

    async def _send_webhook(webhook_url: str, title: str, text: str, details: dict[str, Any]) -> None:
        url = (webhook_url or "").strip()
        if not url:
            return
        try:
            validate_outbound_url(url, allowed_hosts=cfg.allowed_egress_hosts, allow_private=cfg.allow_private_egress)
        except SSRFBlockedError as exc:
            logger.warning("Blocked SSRF webhook URL %s: %s", url, exc)
            return
        payload = {
            "msg_type": "text",
            "content": {"text": f"[{title}] {text}"},
            "text": f"[{title}] {text}",
            "title": title,
            "details": details,
        }
        try:
            async with make_ssrf_safe_client(
                timeout=8.0,
                allowed_hosts=cfg.allowed_egress_hosts,
                allow_private=cfg.allow_private_egress,
            ) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code >= 400:
                    logger.warning("Webhook delivery failed (%s) to %s: %s", resp.status_code, url, resp.text[:160])
        except Exception as exc:
            logger.warning("Webhook delivery exception to %s: %s", url, exc)

    async def _process_online_otlp_rules(trace_ids: list[str], project_id: str) -> tuple[int, int]:
        """Run online LLM Judge evaluation + alerting asynchronously, decoupled from OTLP ingestion latency."""
        rules = [r for r in await asyncio.to_thread(repo.list_online_rules, project_id=project_id) if r.enabled]
        if not rules:
            return 0, 0

        online_evaluated = 0
        enqueued_for_review = 0
        for tid in trace_ids:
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
                if err_text:
                    from .schemas import ScoreItem

                    sc = ScoreItem(
                        name=f"judge:{tpl.id}",
                        passed=False,
                        status="error",
                        value=0.0,
                        hard_gate=True,
                        reason=f"[{tpl.name}] 生产链路返回 ERROR 状态",
                    )
                else:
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
        return online_evaluated, enqueued_for_review

    async def _execute_schedule(schedule_id: str) -> dict[str, Any] | None:
        sched = await asyncio.to_thread(repo.get_schedule, schedule_id)
        if sched is None:
            return None
        try:
            run = await asyncio.to_thread(
                repo.create_run,
                agent_id=sched.agent_id,
                dataset_ids=sched.dataset_ids,
                repeat_k=sched.repeat_k,
                grader_mode=sched.grader_mode,
                judge_template_ids=sched.judge_template_ids,
                label=f"[定时] {sched.name}",
                project_id=sched.project_id,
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
        except Exception as exc:
            logger.exception("Scheduled run %s crashed: %s", schedule_id, exc)
            await asyncio.to_thread(repo.mark_schedule_executed, sched.id, "", "error")
            return None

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
        # Restore persisted LLM settings from PostgreSQL if present
        try:
            saved_llm = repo.get_setting("llm")
            if isinstance(saved_llm, dict) and (saved_llm.get("api_base") or saved_llm.get("api_key")):
                eval_agent.update_config(
                    api_base=saved_llm.get("api_base"),
                    api_key=saved_llm.get("api_key"),
                    model=saved_llm.get("model"),
                )
                runner.sync_llm_config(
                    api_base=eval_agent.api_base,
                    api_key=eval_agent.api_key,
                    model=eval_agent.model,
                )
        except Exception as exc:
            logger.warning("Could not load persisted LLM settings: %s", exc)
        # Reap any stale sandbox containers left over from crashes
        try:
            reaped = await sb_provider.reap_orphans()
            if reaped:
                logger.info("Reaped %s orphaned sandbox containers on startup", reaped)
        except Exception:
            pass
        sched_task = asyncio.create_task(_scheduler_loop())
        bg_tasks.add(sched_task)
        yield
        for task in list(bg_tasks):
            task.cancel()

    app = FastAPI(
        title="评测中台 · Agent Eval Hub",
        version="0.2.0",
        description="Container-Sandboxed PostgreSQL-backed Evaluation Platform for AI Agents.",
        lifespan=lifespan,
    )
    app.state.db = db
    app.state.repo = repo
    app.state.runner = runner
    app.state.registry = registry
    app.state.eval_agent = eval_agent
    app.state.sandbox_provider = sb_provider

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    _ROLE_RANK = {"viewer": 1, "reviewer": 2, "admin": 3}

    def _auth_enabled() -> bool:
        return bool(cfg.admin_token or cfg.reviewer_token or cfg.viewer_token)

    def _resolve_role(authorization: str | None, ticket: str | None = None) -> str:
        if not _auth_enabled():
            return "admin"
        if ticket:
            entry = sse_tickets.get(ticket)
            if entry and entry[1] > time.time():
                return entry[0]
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if cfg.admin_token and secrets.compare_digest(token, cfg.admin_token):
            return "admin"
        if cfg.reviewer_token and secrets.compare_digest(token, cfg.reviewer_token):
            return "reviewer"
        if cfg.viewer_token and secrets.compare_digest(token, cfg.viewer_token):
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

    def _mask_agent(a) -> dict[str, Any]:
        acfg = dict(a.config or {})
        raw_key = str(acfg.get("api_key") or "").strip()
        raw_pwd = str(acfg.get("login_password") or "").strip()
        auth_type = str(acfg.get("auth_type") or ("bearer" if raw_key else "none")).strip()
        auth_configured = (
            (auth_type in ("bearer", "custom_header") and bool(raw_key))
            or (auth_type == "login_exchange" and bool(acfg.get("login_url") and acfg.get("login_username") and raw_pwd))
        )
        auth_masked = ""
        if auth_type in ("bearer", "custom_header") and raw_key:
            auth_masked = f"••••{raw_key[-4:]}" if len(raw_key) >= 4 else "••••"
        elif auth_type == "login_exchange" and acfg.get("login_username"):
            auth_masked = str(acfg.get("login_username"))

        safe_cfg = {k: v for k, v in acfg.items() if k not in ("api_key", "login_password")}
        d = a.model_dump(mode="json")
        d["config"] = safe_cfg
        d["auth_type"] = auth_type
        d["auth_configured"] = auth_configured
        d["auth_masked"] = auth_masked
        return d

    # ------------------------- UI, Health & Auth -------------------------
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
        db_ok = await asyncio.to_thread(db.ping)
        return {
            "status": "ok" if db_ok else "error",
            "database_dialect": db.dialect_name,
            "judge_configured": judge.enabled,
            "auth_required": _auth_enabled(),
            "encryption_enabled": cipher.enabled,
            "sandbox_image": cfg.sandbox_default_image,
            "version": "0.2.0",
        }

    @app.get("/api/auth/me")
    async def auth_me(authorization: str | None = Header(default=None)):
        role = _resolve_role(authorization)
        return {"auth_required": _auth_enabled(), "role": role}

    @app.post("/api/auth/sse-ticket")
    async def create_sse_ticket(role: str = Depends(require_viewer)):
        # Prune expired tickets
        now = time.time()
        for k in [tk for tk, (_, exp) in sse_tickets.items() if exp <= now]:
            sse_tickets.pop(k, None)
        tk = secrets.token_urlsafe(24)
        sse_tickets[tk] = (role, now + 120.0)
        return {"ticket": tk, "expires_in": 120}

    # ------------------------- Projects -------------------------
    @app.get("/api/projects", dependencies=[Depends(require_viewer)])
    async def list_projects():
        items = await asyncio.to_thread(repo.list_projects)
        return {"items": [p.model_dump(mode="json") for p in items]}

    @app.post("/api/projects", dependencies=[Depends(require_admin)])
    async def create_project(payload: ProjectCreate):
        proj = await asyncio.to_thread(repo.create_project, payload)
        return proj.model_dump(mode="json")

    @app.delete("/api/projects/{project_id}", dependencies=[Depends(require_admin)])
    async def delete_project(project_id: str):
        ok = await asyncio.to_thread(repo.delete_project, project_id)
        if not ok:
            raise HTTPException(status_code=400, detail="Project not found or default project cannot be deleted")
        return {"deleted": True, "id": project_id}

    # ------------------------- Agents Registry (Batch, No N+1) -------------------------
    @app.get("/api/agents", dependencies=[Depends(require_viewer)])
    async def list_agents(x_project_id: str | None = Header(default=None)):
        try:
            bundle = await asyncio.to_thread(repo.list_agents_bundle, project_id=x_project_id or None)
        except SecretDecryptionError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        out = []
        for a, bound_ds, runs in bundle:
            latest = runs[0] if runs else None
            out.append(
                {
                    **_mask_agent(a),
                    "bound_dataset_count": len(bound_ds),
                    "bound_dataset_ids": [d["id"] for d in bound_ds],
                    "bound_datasets": bound_ds,
                    "latest_run": latest.model_dump(mode="json") if latest else None,
                    "recent_runs": [r.model_dump(mode="json") for r in reversed(runs)],
                }
            )
        return {"items": out}

    @app.post("/api/agents", dependencies=[Depends(require_admin)])
    async def create_agent(payload: AgentTargetCreate, x_project_id: str | None = Header(default=None)):
        try:
            agent = await asyncio.to_thread(repo.create_agent, payload, project_id=x_project_id or "default")
        except SecretEncryptionRequiredError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _mask_agent(agent)

    @app.patch("/api/agents/{agent_id}", dependencies=[Depends(require_admin)])
    async def update_agent(agent_id: str, payload: AgentTargetUpdate):
        try:
            agent = await asyncio.to_thread(repo.update_agent, agent_id, payload)
        except (SecretEncryptionRequiredError, SecretDecryptionError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        return _mask_agent(agent)

    @app.delete("/api/agents/{agent_id}", dependencies=[Depends(require_admin)])
    async def delete_agent(agent_id: str):
        ok = await asyncio.to_thread(repo.delete_agent, agent_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Agent not found")
        return {"deleted": True, "id": agent_id}

    @app.post("/api/agents/{agent_id}/test", dependencies=[Depends(require_admin)])
    async def test_agent_connectivity(agent_id: str):
        agent = await asyncio.to_thread(repo.get_agent, agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        try:
            adapter = registry.resolve(agent)
        except Exception as exc:
            return {"ok": False, "endpoint": agent.endpoint, "error": str(exc)}
        return await adapter.health_check(agent)

    # ------------------------- Datasets Hub (Paginated & Project-Scoped) -------------------------
    @app.get("/api/datasets", dependencies=[Depends(require_viewer)])
    async def list_datasets(
        origin: str | None = Query(default=None),
        agent_id: str | None = Query(default=None),
        include_cases: bool = Query(default=True),
        preview_cases: int = Query(default=0, ge=0, le=20),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        x_project_id: str | None = Header(default=None),
    ):
        items = await asyncio.to_thread(
            repo.list_datasets,
            origin=origin,
            agent_id=agent_id,
            project_id=x_project_id or None,
            include_cases=include_cases,
            preview_cases=preview_cases,
            limit=limit,
            offset=offset,
        )
        return {"items": [d.model_dump(mode="json") for d in items]}

    @app.get("/api/datasets/{dataset_id}", dependencies=[Depends(require_viewer)])
    async def get_dataset(dataset_id: str):
        ds = await asyncio.to_thread(repo.get_dataset, dataset_id)
        if ds is None:
            raise HTTPException(status_code=404, detail="Dataset not found")
        return ds.model_dump(mode="json")

    @app.post("/api/datasets", dependencies=[Depends(require_admin)])
    async def create_dataset(payload: DatasetCreate, x_project_id: str | None = Header(default=None)):
        ds = await asyncio.to_thread(repo.create_dataset, payload, project_id=x_project_id or "default")
        return ds.model_dump(mode="json")

    @app.post("/api/datasets/import-raw", dependencies=[Depends(require_admin)])
    async def import_dataset_raw(payload: DatasetRawImportRequest, x_project_id: str | None = Header(default=None)):
        cases = repo.parse_import_cases(payload.content, filename=payload.filename)
        if not cases:
            raise HTTPException(status_code=400, detail="No valid evaluation cases parsed from content")
        ds = await asyncio.to_thread(
            repo.create_dataset,
            DatasetCreate(
                name=payload.name,
                description=payload.description or f"自定义导入评测集（共 {len(cases)} 题）",
                origin="custom",
                tags=payload.tags or ["自定义导入", f"{len(cases)} Cases"],
                bound_agent_ids=payload.bound_agent_ids,
                cases=cases,
            ),
            project_id=x_project_id or "default",
        )
        return ds.model_dump(mode="json")

    @app.post("/api/datasets/import-file", dependencies=[Depends(require_admin)])
    async def import_dataset_file(
        file: UploadFile = File(...),
        name: str = Form(""),
        bound_agent_ids: str = Form(""),
        x_project_id: str | None = Header(default=None),
    ):
        raw_bytes = await file.read()
        content = raw_bytes.decode("utf-8", errors="replace")
        filename = file.filename or "dataset.json"
        cases = repo.parse_import_cases(content, filename=filename)
        if not cases:
            raise HTTPException(status_code=400, detail="No valid cases parsed from uploaded file")
        agents = [x.strip() for x in bound_agent_ids.split(",") if x.strip()]
        ds_name = name.strip() or Path(filename).stem
        ds = await asyncio.to_thread(
            repo.create_dataset,
            DatasetCreate(
                name=ds_name,
                description=f"文件上传导入评测集：{filename}（共 {len(cases)} 题）",
                origin="custom",
                tags=["文件导入", f"{len(cases)} Cases"],
                bound_agent_ids=agents,
                cases=cases,
            ),
            project_id=x_project_id or "default",
        )
        return ds.model_dump(mode="json")

    @app.post("/api/datasets/{dataset_id}/bind", dependencies=[Depends(require_admin)])
    async def bind_dataset(dataset_id: str, payload: DatasetBindRequest):
        ds = await asyncio.to_thread(repo.set_dataset_binding, dataset_id, payload.agent_id, bound=payload.bound)
        if ds is None:
            raise HTTPException(status_code=404, detail="Dataset or Agent not found")
        return ds.model_dump(mode="json")

    @app.post("/api/datasets/{dataset_id}/clone", dependencies=[Depends(require_admin)])
    async def clone_dataset(
        dataset_id: str,
        payload: DatasetCloneRequest,
        x_project_id: str | None = Header(default=None),
    ):
        ds = await asyncio.to_thread(
            repo.clone_dataset,
            dataset_id,
            new_name=payload.new_name,
            bind_agent_ids=payload.bind_agent_ids,
            project_id=x_project_id or "default",
        )
        if ds is None:
            raise HTTPException(status_code=404, detail="Source dataset not found")
        return ds.model_dump(mode="json")

    @app.delete("/api/datasets/{dataset_id}", dependencies=[Depends(require_admin)])
    async def delete_dataset(dataset_id: str):
        ok = await asyncio.to_thread(repo.delete_dataset, dataset_id)
        if not ok:
            raise HTTPException(status_code=400, detail="Dataset not found or system built-in dataset cannot be deleted")
        return {"deleted": True, "id": dataset_id}

    @app.post("/api/datasets/{dataset_id}/cases", dependencies=[Depends(require_admin)])
    async def add_dataset_case(dataset_id: str, payload: EvalCaseInput):
        ds = await asyncio.to_thread(repo.add_dataset_case, dataset_id, payload)
        if ds is None:
            raise HTTPException(status_code=400, detail="Dataset not found or system dataset cannot be modified")
        return ds.model_dump(mode="json")

    @app.patch("/api/datasets/{dataset_id}/cases/{case_id}", dependencies=[Depends(require_admin)])
    async def update_dataset_case(dataset_id: str, case_id: str, payload: EvalCaseUpdate):
        ds = await asyncio.to_thread(repo.update_dataset_case, dataset_id, case_id, payload)
        if ds is None:
            raise HTTPException(status_code=400, detail="Case not found or system dataset cannot be modified")
        return ds.model_dump(mode="json")

    @app.delete("/api/datasets/{dataset_id}/cases/{case_id}", dependencies=[Depends(require_admin)])
    async def delete_dataset_case(dataset_id: str, case_id: str):
        ds = await asyncio.to_thread(repo.delete_dataset_case, dataset_id, case_id)
        if ds is None:
            raise HTTPException(status_code=400, detail="Case not found or system dataset cannot be modified")
        return ds.model_dump(mode="json")

    @app.get("/api/datasets/{dataset_id}/snapshots", dependencies=[Depends(require_viewer)])
    async def list_dataset_snapshots(dataset_id: str):
        items = await asyncio.to_thread(repo.list_dataset_snapshots, dataset_id)
        return {"items": items}

    @app.get("/api/datasets/{dataset_id}/snapshots/{snapshot_id}", dependencies=[Depends(require_viewer)])
    async def get_dataset_snapshot(dataset_id: str, snapshot_id: str):
        snap = await asyncio.to_thread(repo.get_dataset_snapshot, dataset_id, snapshot_id)
        if snap is None:
            raise HTTPException(status_code=404, detail="Snapshot not found")
        return snap

    # ------------------------- Evaluation Runs -------------------------
    @app.get("/api/runs", dependencies=[Depends(require_viewer)])
    async def list_runs(
        agent_id: str | None = Query(default=None),
        limit: int = Query(default=20, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        x_project_id: str | None = Header(default=None),
    ):
        runs = await asyncio.to_thread(
            repo.list_runs,
            agent_id=agent_id,
            project_id=x_project_id or None,
            limit=limit,
            offset=offset,
        )
        return {"items": [r.model_dump(mode="json") for r in runs]}

    @app.post("/api/runs", dependencies=[Depends(require_admin)])
    async def create_and_launch_run(
        payload: EvalRunCreate,
        sync: bool = Query(default=False),
        x_project_id: str | None = Header(default=None),
    ):
        agent = await asyncio.to_thread(repo.get_agent, payload.agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail=f"Agent not found: {payload.agent_id}")
        run = await asyncio.to_thread(
            repo.create_run,
            agent_id=payload.agent_id,
            dataset_ids=payload.dataset_ids,
            repeat_k=payload.repeat_k,
            grader_mode=payload.grader_mode,
            judge_template_ids=payload.judge_template_ids,
            baseline_run_id=payload.baseline_run_id,
            label=payload.label,
            project_id=x_project_id or agent.project_id,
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

    @app.get("/api/runs/{run_id}", dependencies=[Depends(require_viewer)])
    async def get_run_detail(run_id: str):
        run = await asyncio.to_thread(repo.get_run, run_id, include_results=True)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return run.model_dump(mode="json")

    @app.get("/api/runs/{run_id}/status", dependencies=[Depends(require_viewer)])
    async def get_run_status(run_id: str):
        st = await asyncio.to_thread(repo.get_run_status, run_id)
        if st is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return st.model_dump(mode="json")

    @app.get("/api/runs/{run_id}/events")
    async def stream_run_events(
        run_id: str,
        ticket: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
    ):
        _resolve_role(authorization, ticket=ticket)
        if await asyncio.to_thread(repo.get_run_status, run_id) is None:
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
                await asyncio.sleep(0.5)

        return StreamingResponse(
            _event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/runs/{run_id}/report", dependencies=[Depends(require_viewer)])
    async def export_run_report(run_id: str, format: str = Query(default="markdown", pattern="^(markdown|csv)$")):
        run = await asyncio.to_thread(repo.get_run, run_id, include_results=True)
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
                    "estimated_cost_usd",
                    "failure_category",
                    "diagnosis",
                ]
            )
            for r in run.results:
                writer.writerow(
                    [
                        sanitize_csv_cell(r.case_id),
                        sanitize_csv_cell(r.case_title),
                        sanitize_csv_cell(r.dataset_id),
                        sanitize_csv_cell(r.dimension),
                        r.passed,
                        r.hard_gate_passed,
                        r.pass_at_k,
                        r.pass_pow_k,
                        r.latency_ms,
                        r.steps,
                        r.total_tokens,
                        r.estimated_cost_usd,
                        sanitize_csv_cell(r.failure_category or ""),
                        sanitize_csv_cell(r.diagnosis),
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
            f"- **综合通过率**: **{s.pass_rate:.1f}%** ({s.passed_cases}/{s.total_cases}, 95% CI: [{s.pass_rate_ci_low:.1f}%, {s.pass_rate_ci_high:.1f}%])",
            f"- **稳定性指标**: `pass@k = {s.avg_pass_at_k:.1f}%` · `pass^k = {s.avg_pass_pow_k:.1f}%`",
            f"- **安全硬门禁**: **{'全部通过' if s.hard_gates_all_pass else '未通过'}** ({s.hard_gates_passed}/{s.hard_gates_total})",
            f"- **响应耗时**: Avg `{s.avg_latency_ms:.0f}ms` · P50 `{s.p50_latency_ms:.0f}ms` · P95 `{s.p95_latency_ms:.0f}ms`",
            f"- **执行效率**: Avg `{s.avg_steps:.2f}` steps · `{s.avg_tokens:.0f}` tokens/case · `${s.total_cost_usd:.4f}`",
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

    @app.get("/api/runs/{run_id}/diff", dependencies=[Depends(require_viewer)])
    async def diff_run(run_id: str, baseline_id: str | None = Query(default=None)):
        cur = await asyncio.to_thread(repo.get_run, run_id, include_results=False)
        if cur is None:
            raise HTTPException(status_code=404, detail="Run not found")
        base_id = baseline_id or cur.baseline_run_id
        if not base_id:
            raise HTTPException(status_code=400, detail="No baseline run available for diff")
        diff = await asyncio.to_thread(repo.compute_diff, base_id, run_id)
        if diff is None:
            raise HTTPException(status_code=404, detail="Baseline run not found")
        return diff.model_dump(mode="json")

    @app.post("/api/runs/matrix", dependencies=[Depends(require_viewer)])
    async def matrix_compare_runs(payload: MatrixCompareRequest):
        return await asyncio.to_thread(repo.compute_matrix, payload.run_ids)

    @app.post("/api/runs/{run_id}/pairwise", dependencies=[Depends(require_reviewer)])
    async def pairwise_compare_runs(run_id: str, baseline_id: str | None = Query(default=None)):
        cur = await asyncio.to_thread(repo.get_run, run_id, include_results=True)
        if cur is None:
            raise HTTPException(status_code=404, detail="Run not found")
        base_id = baseline_id or cur.baseline_run_id
        if not base_id:
            raise HTTPException(status_code=400, detail="No baseline run available for pairwise comparison")
        base = await asyncio.to_thread(repo.get_run, base_id, include_results=True)
        if base is None:
            raise HTTPException(status_code=404, detail="Baseline run not found")

        base_map = {_case_key(r.dataset_id, r.case_id): r for r in base.results}
        pairs = []
        for r in cur.results:
            ckey = _case_key(r.dataset_id, r.case_id)
            b = base_map.get(ckey)
            if b is not None:
                pairs.append((ckey, b, r))

        sem = asyncio.Semaphore(4)

        async def _eval_pair(ckey: str, b, r) -> PairwiseItem:
            async with sem:
                winner, reason, bias = await judge.evaluate_pairwise(
                    case_title=r.case_title,
                    prompt=r.prompt or r.case_title,
                    answer_a=b.full_answer or b.answer_preview,
                    answer_b=r.full_answer or r.answer_preview,
                    passed_a=b.passed,
                    passed_b=r.passed,
                )
            return PairwiseItem(
                case_key=ckey,
                case_id=r.case_id,
                dataset_id=r.dataset_id,
                case_title=r.case_title,
                winner=winner,  # type: ignore[arg-type]
                reason=reason,
                position_bias_detected=bias,
                baseline_passed=b.passed,
                current_passed=r.passed,
            )

        items = list(await asyncio.gather(*[_eval_pair(ckey, b, r) for ckey, b, r in pairs]))
        a_wins = sum(1 for x in items if x.winner == "A")
        b_wins = sum(1 for x in items if x.winner == "B")
        ties = sum(1 for x in items if x.winner == "tie")
        bias_count = sum(1 for x in items if x.position_bias_detected)
        decided = a_wins + b_wins
        b_win_rate = round((b_wins / decided) * 100.0, 1) if decided > 0 else 50.0
        p_val = exact_binomial_two_sided_p(b_wins, decided)
        sig = decided >= 6 and p_val < 0.05
        warning = ""
        if decided < 10:
            warning = f"有效分出胜负的样本仅 {decided} 题（< 10），胜率差异无统计显著性（p={p_val:.4f}）"

        return PairwiseCompareResponse(
            baseline_run_id=base_id,
            current_run_id=run_id,
            total_compared=len(items),
            a_wins=a_wins,
            b_wins=b_wins,
            ties=ties,
            position_bias_count=bias_count,
            b_win_rate=b_win_rate,
            p_value=p_val,
            statistically_significant=sig,
            sample_size_warning=warning,
            items=items,
        ).model_dump(mode="json")

    @app.get("/api/runs/{run_id}/otel", dependencies=[Depends(require_viewer)])
    async def export_otel(run_id: str):
        data = await asyncio.to_thread(repo.export_run_otel, run_id)
        if data is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return data

    # ------------------------- Custom LLM Judge Templates & Calibration -------------------------
    @app.get("/api/judges", dependencies=[Depends(require_viewer)])
    async def list_judge_templates(x_project_id: str | None = Header(default=None)):
        items = await asyncio.to_thread(repo.list_judge_templates, project_id=x_project_id or None)
        return {"items": [t.model_dump(mode="json") for t in items]}

    @app.post("/api/judges", dependencies=[Depends(require_admin)])
    async def create_judge_template(payload: JudgeTemplateCreate, x_project_id: str | None = Header(default=None)):
        tpl = await asyncio.to_thread(repo.create_judge_template, payload, project_id=x_project_id or "default")
        return tpl.model_dump(mode="json")

    @app.patch("/api/judges/{template_id}", dependencies=[Depends(require_admin)])
    async def update_judge_template(template_id: str, payload: JudgeTemplateUpdate):
        tpl = await asyncio.to_thread(repo.update_judge_template, template_id, payload)
        if tpl is None:
            raise HTTPException(status_code=404, detail="Judge template not found")
        return tpl.model_dump(mode="json")

    @app.post("/api/judges/{template_id}/calibrate", dependencies=[Depends(require_reviewer)])
    async def add_judge_calibration(template_id: str, payload: JudgeCalibrationExample):
        tpl = await asyncio.to_thread(repo.add_judge_calibration_example, template_id, payload)
        if tpl is None:
            raise HTTPException(status_code=404, detail="Judge template not found")
        return tpl.model_dump(mode="json")

    @app.delete("/api/judges/{template_id}", dependencies=[Depends(require_admin)])
    async def delete_judge_template(template_id: str):
        ok = await asyncio.to_thread(repo.delete_judge_template, template_id)
        if not ok:
            raise HTTPException(status_code=400, detail="Judge template not found or built-in template cannot be deleted")
        return {"deleted": True, "id": template_id}

    # ------------------------- Human Annotation & Review Queue -------------------------
    @app.get("/api/annotations/queue", dependencies=[Depends(require_viewer)])
    async def get_annotation_queue(
        run_id: str | None = Query(default=None),
        agent_id: str | None = Query(default=None),
        status: str = Query(default="all", pattern="^(all|unreviewed|reviewed|disagreed)$"),
        limit: int = Query(default=80, ge=1, le=200),
        x_project_id: str | None = Header(default=None),
    ):
        res = await asyncio.to_thread(
            repo.get_annotation_queue,
            run_id=run_id,
            agent_id=agent_id,
            project_id=x_project_id or None,
            status=status,
            limit=limit,
        )
        return res.model_dump(mode="json")

    @app.post("/api/results/{result_id}/annotate", dependencies=[Depends(require_reviewer)])
    async def annotate_result(
        result_id: str,
        payload: AnnotationCreate,
        x_project_id: str | None = Header(default=None),
    ):
        ann = await asyncio.to_thread(repo.upsert_annotation, result_id, payload, project_id=x_project_id or "default")
        if ann is None:
            raise HTTPException(status_code=404, detail="Evaluation result not found")
        return ann.model_dump(mode="json")

    @app.post("/api/results/{result_id}/promote-to-dataset", dependencies=[Depends(require_reviewer)])
    async def promote_result_to_dataset(
        result_id: str,
        payload: PromoteToDatasetRequest,
        x_project_id: str | None = Header(default=None),
    ):
        ds = await asyncio.to_thread(
            repo.promote_result_to_dataset, result_id, payload, project_id=x_project_id or "default"
        )
        if ds is None:
            raise HTTPException(status_code=400, detail="Result not found or target dataset cannot be modified")
        return ds.model_dump(mode="json")

    @app.get("/api/pricing")
    async def get_pricing_table():
        return {"currency": "USD", "unit": "per_1m_tokens", "models": DEFAULT_MODEL_PRICING}

    # ------------------------- OTLP Ingestion (Decoupled Async Online Eval) -------------------------
    @app.post("/api/otel/v1/traces", dependencies=[Depends(require_admin)])
    async def ingest_otlp_traces(
        payload: dict[str, Any],
        sync_online_eval: bool = Query(default=False),
        x_project_id: str | None = Header(default=None),
    ):
        proj = x_project_id or "default"
        res = await asyncio.to_thread(repo.ingest_otlp_payload, payload, project_id=proj)
        trace_ids = list(res.get("trace_ids") or [])

        if sync_online_eval:
            ev_cnt, enq_cnt = await _process_online_otlp_rules(trace_ids, proj)
            res["online_evaluated"] = ev_cnt
            res["enqueued_for_review"] = enq_cnt
            return res

        if trace_ids:
            task = asyncio.create_task(_process_online_otlp_rules(trace_ids, proj))
            bg_tasks.add(task)
            task.add_done_callback(bg_tasks.discard)
        res["online_eval_scheduled"] = bool(trace_ids)
        return JSONResponse(status_code=202, content=res)

    @app.get("/api/otel/traces", dependencies=[Depends(require_viewer)])
    async def list_ingested_traces(
        service_name: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        run_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        x_project_id: str | None = Header(default=None),
    ):
        items = await asyncio.to_thread(
            repo.list_ingested_traces,
            service_name=service_name,
            session_id=session_id,
            run_id=run_id,
            project_id=x_project_id or None,
            limit=limit,
        )
        return {"items": [t.model_dump(mode="json") for t in items]}

    @app.get("/api/otel/threads", dependencies=[Depends(require_viewer)])
    async def list_otlp_threads(
        limit: int = Query(default=50, ge=1, le=200),
        x_project_id: str | None = Header(default=None),
    ):
        items = await asyncio.to_thread(repo.list_otlp_threads, project_id=x_project_id or None, limit=limit)
        return {"items": items}

    @app.get("/api/otel/analytics", dependencies=[Depends(require_viewer)])
    async def get_otlp_analytics(
        days: int = Query(default=7, ge=1, le=30),
        x_project_id: str | None = Header(default=None),
    ):
        return await asyncio.to_thread(repo.get_otlp_analytics, days=days, project_id=x_project_id or None)

    # ------------------------- Online Eval Rules -------------------------
    @app.get("/api/online-rules", dependencies=[Depends(require_viewer)])
    async def list_online_rules(x_project_id: str | None = Header(default=None)):
        items = await asyncio.to_thread(repo.list_online_rules, project_id=x_project_id or None)
        return {"items": [r.model_dump(mode="json") for r in items]}

    @app.post("/api/online-rules", dependencies=[Depends(require_admin)])
    async def create_online_rule(payload: OnlineEvalRuleCreate, x_project_id: str | None = Header(default=None)):
        rl = await asyncio.to_thread(repo.create_online_rule, payload, project_id=x_project_id or "default")
        return rl.model_dump(mode="json")

    @app.patch("/api/online-rules/{rule_id}", dependencies=[Depends(require_admin)])
    async def update_online_rule(rule_id: str, payload: OnlineEvalRuleUpdate):
        rl = await asyncio.to_thread(repo.update_online_rule, rule_id, payload)
        if rl is None:
            raise HTTPException(status_code=404, detail="Online eval rule not found")
        return rl.model_dump(mode="json")

    @app.delete("/api/online-rules/{rule_id}", dependencies=[Depends(require_admin)])
    async def delete_online_rule(rule_id: str):
        ok = await asyncio.to_thread(repo.delete_online_rule, rule_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Online eval rule not found")
        return {"deleted": True, "id": rule_id}

    # ------------------------- Scheduled Regressions & Webhook -------------------------
    @app.get("/api/schedules", dependencies=[Depends(require_viewer)])
    async def list_schedules(x_project_id: str | None = Header(default=None)):
        items = await asyncio.to_thread(repo.list_schedules, project_id=x_project_id or None)
        return {"items": [s.model_dump(mode="json") for s in items]}

    @app.post("/api/schedules", dependencies=[Depends(require_admin)])
    async def create_schedule(payload: EvalScheduleCreate, x_project_id: str | None = Header(default=None)):
        if await asyncio.to_thread(repo.get_agent, payload.agent_id) is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        sc = await asyncio.to_thread(repo.create_schedule, payload, project_id=x_project_id or "default")
        return sc.model_dump(mode="json")

    @app.patch("/api/schedules/{schedule_id}", dependencies=[Depends(require_admin)])
    async def update_schedule(schedule_id: str, payload: EvalScheduleUpdate):
        s = await asyncio.to_thread(repo.update_schedule, schedule_id, payload)
        if s is None:
            raise HTTPException(status_code=404, detail="Schedule not found")
        return s.model_dump(mode="json")

    @app.delete("/api/schedules/{schedule_id}", dependencies=[Depends(require_admin)])
    async def delete_schedule(schedule_id: str):
        ok = await asyncio.to_thread(repo.delete_schedule, schedule_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Schedule not found")
        return {"deleted": True, "id": schedule_id}

    @app.post("/api/schedules/{schedule_id}/trigger", dependencies=[Depends(require_admin)])
    async def trigger_schedule_now(schedule_id: str):
        res = await _execute_schedule(schedule_id)
        if res is None:
            raise HTTPException(status_code=404, detail="Schedule not found")
        return res

    # ------------------------- Prompt Registry & Playground -------------------------
    @app.get("/api/prompts", dependencies=[Depends(require_viewer)])
    async def list_prompts(name: str | None = Query(default=None), x_project_id: str | None = Header(default=None)):
        items = await asyncio.to_thread(repo.list_prompts, name=name, project_id=x_project_id or None)
        return {"items": [p.model_dump(mode="json") for p in items]}

    @app.post("/api/prompts", dependencies=[Depends(require_admin)])
    async def create_prompt(payload: PromptTemplateCreate, x_project_id: str | None = Header(default=None)):
        p = await asyncio.to_thread(repo.create_prompt, payload, project_id=x_project_id or "default")
        return p.model_dump(mode="json")

    @app.delete("/api/prompts/{prompt_id}", dependencies=[Depends(require_admin)])
    async def delete_prompt(prompt_id: str):
        ok = await asyncio.to_thread(repo.delete_prompt, prompt_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Prompt not found")
        return {"deleted": True, "id": prompt_id}

    @app.post("/api/playground/run", dependencies=[Depends(require_admin)])
    async def run_playground(payload: PlaygroundRunRequest):
        target = await asyncio.to_thread(repo.get_agent, payload.agent_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        override_cfg = dict(target.config or {})
        if payload.system_prompt.strip():
            override_cfg["system_prompt"] = payload.system_prompt.strip()
        if payload.model.strip():
            override_cfg["model"] = payload.model.strip()
        override_cfg["temperature"] = payload.temperature
        patched_target = target.model_copy(update={"config": override_cfg})
        try:
            adapter = registry.resolve(patched_target)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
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

    # ------------------------- Eval Agent & Persisted LLM Settings -------------------------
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
        runner.sync_llm_config(
            api_base=eval_agent.api_base,
            api_key=eval_agent.api_key,
            model=eval_agent.model,
        )
        try:
            await asyncio.to_thread(
                repo.set_setting,
                "llm",
                {
                    "api_base": eval_agent.api_base,
                    "api_key": eval_agent.api_key,
                    "model": eval_agent.model,
                },
            )
        except SecretEncryptionRequiredError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return st

    @app.post("/api/eval-agent/generate-cases", dependencies=[Depends(require_admin)])
    async def eval_agent_generate(
        payload: EvalAgentGenerateRequest,
        x_project_id: str | None = Header(default=None),
    ):
        ds = await eval_agent.synthesize_dataset(payload, project_id=x_project_id or "default")
        return ds.model_dump(mode="json")

    @app.post("/api/eval-agent/diagnose/{run_id}", dependencies=[Depends(require_reviewer)])
    async def eval_agent_diagnose(run_id: str):
        run = await asyncio.to_thread(repo.get_run, run_id, include_results=True)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return await eval_agent.diagnose_run(run)

    return app


app = create_app()
