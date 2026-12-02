from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapters import AdapterRegistry
from .config import Settings
from .db import Database
from .eval_agent import EvalAgentService
from .repository import EvalRepository
from .runner import EvalRunner
from .schemas import (
    AgentTargetCreate,
    AgentTargetUpdate,
    DatasetCreate,
    EvalAgentGenerateRequest,
    EvalRunCreate,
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


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    db = Database(cfg.database_url)
    repo = EvalRepository(db)
    registry = AdapterRegistry()
    judge = BinaryLLMJudge(cfg.judge_api_base, cfg.judge_api_key, cfg.judge_model)
    runner = EvalRunner(repo=repo, registry=registry, judge=judge)
    eval_agent = EvalAgentService(repo=repo, api_base=cfg.judge_api_base, api_key=cfg.judge_api_key, model=cfg.judge_model)
    bg_tasks: set[asyncio.Task[Any]] = set()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init_schema()
        ensure_default_seeds(repo)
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
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def require_admin(authorization: str | None = Header(default=None)) -> None:
        if not cfg.admin_token:
            return
        expected = f"Bearer {cfg.admin_token}"
        if authorization != expected:
            raise HTTPException(status_code=403, detail="Admin bearer token required")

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

    # ------------------------- Agents Registry -------------------------
    @app.get("/api/agents", dependencies=[Depends(require_admin)])
    async def list_agents():
        agents = repo.list_agents()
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
    async def create_agent(payload: AgentTargetCreate):
        agent = repo.create_agent(payload)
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
        adapter = registry.resolve(agent)
        return await adapter.health_check(agent)

    # ------------------------- Datasets Hub (System + Custom Import) -------------------------
    @app.get("/api/datasets", dependencies=[Depends(require_admin)])
    async def list_datasets(
        origin: str | None = Query(default=None),
        agent_id: str | None = Query(default=None),
    ):
        items = repo.list_datasets(origin=origin, agent_id=agent_id, include_cases=True)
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
            baseline_run_id=payload.baseline_run_id,
            label=payload.label,
        )
        if sync:
            completed = await runner.execute_run(run.id, concurrency=payload.concurrency)
            return completed.model_dump(mode="json")

        task = asyncio.create_task(runner.execute_run(run.id, concurrency=payload.concurrency))
        bg_tasks.add(task)
        task.add_done_callback(bg_tasks.discard)
        return run.model_dump(mode="json")

    @app.get("/api/runs/{run_id}", dependencies=[Depends(require_admin)])
    async def get_run_detail(run_id: str):
        run = repo.get_run(run_id, include_results=True)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return run.model_dump(mode="json")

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

    @app.get("/api/runs/{run_id}/otel", dependencies=[Depends(require_admin)])
    async def export_otel(run_id: str):
        data = repo.export_run_otel(run_id)
        if data is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return data

    # ------------------------- Eval Agent -------------------------
    @app.post("/api/eval-agent/generate-cases", dependencies=[Depends(require_admin)])
    async def eval_agent_generate(payload: EvalAgentGenerateRequest):
        ds = await eval_agent.synthesize_dataset(payload)
        return ds.model_dump(mode="json")

    @app.post("/api/eval-agent/diagnose/{run_id}", dependencies=[Depends(require_admin)])
    async def eval_agent_diagnose(run_id: str):
        run = repo.get_run(run_id, include_results=True)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return eval_agent.diagnose_run(run)

    return app


app = create_app()
