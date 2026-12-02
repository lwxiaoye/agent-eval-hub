from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


ProtocolType = Literal[
    "demo_mock",
    "openai_compat",
    "http_generic",
    "mcp_server",
    "python_plugin",
]


class SpanRecord(BaseModel):
    span_id: str
    parent_id: str | None = None
    name: str
    kind: Literal["llm", "tool", "kb", "mem", "err", "other"] = "other"
    start_ms: float = 0.0
    duration_ms: float = 0.0
    status: Literal["ok", "error"] = "ok"
    attributes: dict[str, Any] = Field(default_factory=dict)


class AgentTargetCreate(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1, max_length=120)
    short_name: str | None = None
    avatar: str | None = None
    protocol: ProtocolType = "openai_compat"
    endpoint: str = Field(..., min_length=1, max_length=500)
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    default_dataset_ids: list[str] = Field(default_factory=list)


class AgentTargetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    short_name: str | None = None
    avatar: str | None = None
    protocol: ProtocolType | None = None
    endpoint: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    config: dict[str, Any] | None = None
    dataset_ids: list[str] | None = None


class AgentTarget(BaseModel):
    id: str
    name: str
    short_name: str
    avatar: str
    protocol: ProtocolType
    endpoint: str
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    status: Literal["online", "degraded", "offline"] = "online"
    created_at: datetime = Field(default_factory=utc_now)


class EvalCaseInput(BaseModel):
    id: str | None = None
    title: str = ""
    dimension: str = "general"
    actor: str = "user"
    prompt: str = Field(..., min_length=1)
    expected_summary: str = ""
    gate_label: str = "Anchor Match"
    hard_gate: bool = False
    assertions: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvalCase(EvalCaseInput):
    id: str
    dataset_id: str


class DatasetCreate(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    origin: Literal["system", "custom"] = "custom"
    tags: list[str] = Field(default_factory=list)
    bound_agent_ids: list[str] = Field(default_factory=list)
    cases: list[EvalCaseInput] = Field(default_factory=list)


class DatasetInfo(BaseModel):
    id: str
    name: str
    description: str = ""
    origin: Literal["system", "custom"] = "custom"
    tags: list[str] = Field(default_factory=list)
    bound_agent_ids: list[str] = Field(default_factory=list)
    case_count: int = 0
    version: str = "v1.0"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    cases: list[EvalCase] = Field(default_factory=list)


class TargetOutput(BaseModel):
    answer: str = ""
    retrieved_chunks: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    approval_triggered: bool = False
    denied: bool = False
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: float = 0.0
    ttft_ms: float | None = None
    steps: int = 1
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    spans: list[SpanRecord] = Field(default_factory=list)
    error: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class ScoreItem(BaseModel):
    name: str
    passed: bool
    value: float = 1.0
    hard_gate: bool = False
    reason: str = ""


class EvalResultRecord(BaseModel):
    id: str
    run_id: str
    dataset_id: str
    case_id: str
    case_title: str
    dimension: str
    passed: bool
    hard_gate_passed: bool = True
    pass_at_k: float = 1.0
    pass_pow_k: float = 1.0
    latency_ms: float = 0.0
    ttft_ms: float | None = None
    steps: int = 1
    total_tokens: int = 0
    failure_category: str | None = None
    diagnosis: str = ""
    answer_preview: str = ""
    scores: list[ScoreItem] = Field(default_factory=list)
    spans: list[SpanRecord] = Field(default_factory=list)


class RunSummary(BaseModel):
    total_cases: int = 0
    passed_cases: int = 0
    pass_rate: float = 0.0
    hard_gates_total: int = 0
    hard_gates_passed: int = 0
    hard_gates_all_pass: bool = True
    avg_latency_ms: float = 0.0
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    avg_steps: float = 0.0
    avg_tokens: float = 0.0
    failure_breakdown: dict[str, int] = Field(default_factory=dict)
    dimension_metrics: list[dict[str, Any]] = Field(default_factory=list)
    latency_split: list[dict[str, Any]] = Field(default_factory=list)


class EvalRunCreate(BaseModel):
    agent_id: str
    dataset_ids: list[str] = Field(..., min_length=1)
    repeat_k: int = Field(default=1, ge=1, le=5)
    grader_mode: Literal["rules", "hybrid"] = "rules"
    concurrency: int = Field(default=4, ge=1, le=16)
    baseline_run_id: str | None = None
    label: str = ""


class EvalRunInfo(BaseModel):
    id: str
    seq: int
    agent_id: str
    dataset_ids: list[str]
    status: Literal["queued", "running", "completed", "failed", "cancelled"] = "queued"
    progress: float = 0.0
    current_step: str = ""
    repeat_k: int = 1
    grader_mode: Literal["rules", "hybrid"] = "rules"
    baseline_run_id: str | None = None
    label: str = ""
    summary: RunSummary = Field(default_factory=RunSummary)
    created_at: datetime = Field(default_factory=utc_now)
    finished_at: datetime | None = None
    results: list[EvalResultRecord] = Field(default_factory=list)


class RunDiffItem(BaseModel):
    case_id: str
    case_title: str
    dataset_id: str
    baseline_passed: bool | None = None
    current_passed: bool
    delta: Literal["fixed", "regression", "stable_pass", "still_fail", "new"]
    latency_delta_ms: float = 0.0
    tokens_delta: int = 0


class RunDiffResponse(BaseModel):
    baseline_run_id: str
    current_run_id: str
    pass_rate_delta: float
    avg_latency_delta_ms: float
    fixed_count: int
    regression_count: int
    items: list[RunDiffItem]


class EvalAgentGenerateRequest(BaseModel):
    agent_id: str
    focus: str = "RAG Accuracy + ACL Isolation + Tool Trajectory"
    count: int = Field(default=4, ge=1, le=20)
    source_text: str = ""
    dataset_name: str = ""
