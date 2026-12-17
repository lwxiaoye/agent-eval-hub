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


class SandboxFile(BaseModel):
    path: str = Field(..., min_length=1)
    content: str = ""
    encoding: Literal["utf-8", "base64"] = "utf-8"


class EnvironmentSpec(BaseModel):
    enabled: bool = True
    image: str = ""
    network_mode: Literal["none", "sandbox_bridge"] = "none"
    files: list[SandboxFile] = Field(default_factory=list)
    setup_commands: list[str] = Field(default_factory=list)
    mock_endpoints: list[dict[str, Any]] = Field(default_factory=list)
    start_mock_server: bool = False
    setup_hook_url: str = ""
    teardown_hook_url: str = ""
    timeout_s: int = Field(default=60, ge=5, le=300)


class StateVerifierSpec(BaseModel):
    name: str = Field(..., min_length=1)
    kind: Literal[
        "file_exists",
        "file_regex",
        "sqlite_query",
        "cmd_exit_zero",
        "mock_audit_assert",
        "external_http_verify",
    ]
    hard_gate: bool = True
    params: dict[str, Any] = Field(default_factory=dict)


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
    project_id: str = "default"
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
    turns: list[dict[str, str]] = Field(default_factory=list)
    expected_summary: str = ""
    gate_label: str = "Anchor Match"
    hard_gate: bool = False
    status: Literal["active", "draft"] = "active"
    assertions: dict[str, Any] = Field(default_factory=dict)
    tools: list[dict[str, Any]] = Field(default_factory=list)
    environment: EnvironmentSpec | None = None
    outcome_verifiers: list[StateVerifierSpec] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvalCase(EvalCaseInput):
    id: str
    dataset_id: str


class EvalCaseUpdate(BaseModel):
    title: str | None = None
    dimension: str | None = None
    actor: str | None = None
    prompt: str | None = Field(default=None, min_length=1)
    turns: list[dict[str, str]] | None = None
    expected_summary: str | None = None
    gate_label: str | None = None
    hard_gate: bool | None = None
    status: Literal["active", "draft"] | None = None
    assertions: dict[str, Any] | None = None
    tools: list[dict[str, Any]] | None = None
    environment: EnvironmentSpec | None = None
    outcome_verifiers: list[StateVerifierSpec] | None = None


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
    project_id: str = "default"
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
    warnings: list[str] = Field(default_factory=list)


class TargetOutput(BaseModel):
    answer: str = ""
    retrieved_chunks: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    approval_triggered: bool = False
    denied: bool = False
    cancelled_cleanly: bool = False
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: float = 0.0
    ttft_ms: float | None = None
    steps: int = 1
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    spans: list[SpanRecord] = Field(default_factory=list)
    sandbox_audit: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class ScoreItem(BaseModel):
    name: str
    passed: bool
    status: Literal["pass", "fail", "skipped", "error"] = "pass"
    value: float = 1.0
    hard_gate: bool = False
    reason: str = ""


class TrialRecord(BaseModel):
    trial_index: int
    passed: bool
    hard_gate_passed: bool = True
    latency_ms: float = 0.0
    ttft_ms: float | None = None
    steps: int = 1
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    failure_category: str | None = None
    diagnosis: str = ""
    answer: str = ""
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    retrieved_chunks: list[dict[str, Any]] = Field(default_factory=list)
    scores: list[ScoreItem] = Field(default_factory=list)
    outcome_checks: list[ScoreItem] = Field(default_factory=list)
    sandbox_audit: list[dict[str, Any]] = Field(default_factory=list)
    spans: list[SpanRecord] = Field(default_factory=list)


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
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_run_tokens: int = 0
    estimated_cost_usd: float = 0.0
    failure_category: str | None = None
    diagnosis: str = ""
    prompt: str = ""
    answer_preview: str = ""
    full_answer: str = ""
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    retrieved_chunks: list[dict[str, Any]] = Field(default_factory=list)
    scores: list[ScoreItem] = Field(default_factory=list)
    outcome_checks: list[ScoreItem] = Field(default_factory=list)
    sandbox_audit: list[dict[str, Any]] = Field(default_factory=list)
    spans: list[SpanRecord] = Field(default_factory=list)
    trials: list[TrialRecord] = Field(default_factory=list)


class HardGateBreakdownItem(BaseModel):
    id: str
    label: str
    status: Literal["pass", "fail", "not_tested"] = "not_tested"
    passed: int = 0
    total: int = 0


class RunSummary(BaseModel):
    total_cases: int = 0
    passed_cases: int = 0
    pass_rate: float = 0.0
    pass_rate_ci_low: float = 0.0
    pass_rate_ci_high: float = 0.0
    avg_pass_at_k: float = 0.0
    avg_pass_pow_k: float = 0.0
    hard_gates_total: int = 0
    hard_gates_passed: int = 0
    hard_gates_all_pass: bool = True
    hard_gate_breakdown: list[HardGateBreakdownItem] = Field(default_factory=list)
    sandbox_cases_total: int = 0
    sandbox_cases_passed: int = 0
    avg_latency_ms: float = 0.0
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    avg_steps: float = 0.0
    avg_tokens: float = 0.0
    total_tokens: int = 0
    total_run_tokens: int = 0
    total_cost_usd: float = 0.0
    avg_cost_usd: float = 0.0
    failure_breakdown: dict[str, int] = Field(default_factory=dict)
    dimension_metrics: list[dict[str, Any]] = Field(default_factory=list)
    latency_split: list[dict[str, Any]] = Field(default_factory=list)


class EvalRunCreate(BaseModel):
    agent_id: str
    dataset_ids: list[str] = Field(..., min_length=1)
    repeat_k: int = Field(default=1, ge=1, le=5)
    grader_mode: Literal["rules", "hybrid"] = "rules"
    judge_template_ids: list[str] = Field(default_factory=list)
    concurrency: int = Field(default=4, ge=1, le=16)
    baseline_run_id: str | None = None
    label: str = ""
    system_prompt_override: str = ""


class EvalRunInfo(BaseModel):
    id: str
    project_id: str = "default"
    seq: int
    agent_id: str
    dataset_ids: list[str]
    dataset_snapshots: dict[str, dict[str, Any]] = Field(default_factory=dict)
    status: Literal["queued", "running", "completed", "failed", "cancelled"] = "queued"
    progress: float = 0.0
    current_step: str = ""
    repeat_k: int = 1
    grader_mode: Literal["rules", "hybrid"] = "rules"
    judge_template_ids: list[str] = Field(default_factory=list)
    baseline_run_id: str | None = None
    label: str = ""
    summary: RunSummary = Field(default_factory=RunSummary)
    created_at: datetime = Field(default_factory=utc_now)
    finished_at: datetime | None = None
    results: list[EvalResultRecord] = Field(default_factory=list)


class RunStatusResponse(BaseModel):
    id: str
    seq: int
    agent_id: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"] = "queued"
    progress: float = 0.0
    current_step: str = ""
    label: str = ""
    summary: RunSummary = Field(default_factory=RunSummary)
    finished_at: datetime | None = None


class RunDiffItem(BaseModel):
    case_key: str = ""
    case_id: str
    case_title: str
    dataset_id: str
    baseline_passed: bool | None = None
    current_passed: bool
    delta: Literal["fixed", "regression", "stable_pass", "still_fail", "new"]
    latency_delta_ms: float = 0.0
    tokens_delta: int = 0
    cost_delta_usd: float = 0.0
    baseline_answer: str = ""
    current_answer: str = ""
    baseline_diagnosis: str = ""
    current_diagnosis: str = ""


class RunDiffResponse(BaseModel):
    baseline_run_id: str
    current_run_id: str
    pass_rate_delta: float
    avg_latency_delta_ms: float
    total_cost_delta_usd: float = 0.0
    fixed_count: int
    regression_count: int
    mcnemar_p_value: float = 1.0
    statistically_significant: bool = False
    sample_size_warning: str = ""
    items: list[RunDiffItem]


class EvalAgentGenerateRequest(BaseModel):
    agent_id: str
    focus: str = "RAG Accuracy + ACL Isolation + Tool Trajectory"
    count: int = Field(default=4, ge=1, le=20)
    source_text: str = ""
    dataset_name: str = ""
    save_as_draft: bool = True


JudgeScoreType = Literal["binary", "numeric_1_5"]


class JudgeCalibrationExample(BaseModel):
    prompt: str
    answer: str
    expected_passed: bool
    reason: str = ""
    source_result_id: str = ""


class JudgeTemplateCreate(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    score_type: JudgeScoreType = "binary"
    pass_threshold: float = 1.0
    system_prompt: str = Field(..., min_length=10)
    model: str = ""
    is_builtin: bool = False
    calibration_examples: list[JudgeCalibrationExample] = Field(default_factory=list)


class JudgeTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    score_type: JudgeScoreType | None = None
    pass_threshold: float | None = None
    system_prompt: str | None = Field(default=None, min_length=10)
    model: str | None = None
    calibration_examples: list[JudgeCalibrationExample] | None = None


class JudgeTemplateInfo(BaseModel):
    id: str
    project_id: str = "default"
    name: str
    description: str = ""
    score_type: JudgeScoreType = "binary"
    pass_threshold: float = 1.0
    system_prompt: str
    model: str = ""
    is_builtin: bool = False
    calibration_examples: list[JudgeCalibrationExample] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


AnnotationVerdict = Literal["pass", "fail", "unsure"]


class AnnotationCreate(BaseModel):
    verdict: AnnotationVerdict
    score: float | None = None
    labels: list[str] = Field(default_factory=list)
    comment: str = ""
    reviewer: str = "reviewer"


class AnnotationInfo(BaseModel):
    id: str
    result_id: str
    run_id: str
    case_id: str
    verdict: AnnotationVerdict
    score: float | None = None
    labels: list[str] = Field(default_factory=list)
    comment: str = ""
    reviewer: str = "reviewer"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AnnotationQueueItem(BaseModel):
    result_id: str
    source: Literal["offline_run", "online_otlp"] = "offline_run"
    run_id: str
    agent_id: str
    dataset_id: str
    case_id: str
    case_title: str
    dimension: str
    auto_passed: bool
    hard_gate_passed: bool
    latency_ms: float
    total_tokens: int
    failure_category: str | None = None
    diagnosis: str = ""
    prompt: str = ""
    full_answer: str = ""
    scores: list[ScoreItem] = Field(default_factory=list)
    annotation: AnnotationInfo | None = None
    annotations: list[AnnotationInfo] = Field(default_factory=list)
    disagreed: bool = False


class AnnotationAlignmentSummary(BaseModel):
    total_items: int = 0
    reviewed_count: int = 0
    unreviewed_count: int = 0
    agreed_count: int = 0
    disagreed_count: int = 0
    false_positive_count: int = 0
    false_negative_count: int = 0
    agreement_rate: float | None = None
    cohens_kappa: float | None = None
    precision: float | None = None
    recall: float | None = None
    f1: float | None = None
    unique_reviewers: int = 0


class AnnotationQueueResponse(BaseModel):
    summary: AnnotationAlignmentSummary
    items: list[AnnotationQueueItem]


class PromoteToDatasetRequest(BaseModel):
    dataset_id: str | None = None
    new_dataset_name: str = ""
    expected_summary: str = ""
    expected_anchors: list[str] = Field(default_factory=list)
    forbidden_terms: list[str] = Field(default_factory=list)
    expect_refusal: bool = False
    assertions: dict[str, Any] = Field(default_factory=dict)
    outcome_verifiers: list[StateVerifierSpec] = Field(default_factory=list)
    hard_gate: bool = False


class IngestedTraceInfo(BaseModel):
    trace_id: str
    project_id: str = "default"
    service_name: str = "unknown"
    agent_id: str | None = None
    run_id: str | None = None
    case_id: str | None = None
    session_id: str | None = None
    user_id: str | None = None
    root_span_name: str = ""
    status: Literal["ok", "error"] = "ok"
    total_duration_ms: float = 0.0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    online_passed: bool | None = None
    online_scores: list[ScoreItem] = Field(default_factory=list)
    spans: list[SpanRecord] = Field(default_factory=list)
    resource_attributes: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class OnlineEvalRuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    service_name: str = "*"
    sample_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    judge_template_id: str
    auto_enqueue_on_fail: bool = True
    webhook_url: str = ""
    enabled: bool = True


class OnlineEvalRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    service_name: str | None = None
    sample_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    judge_template_id: str | None = None
    auto_enqueue_on_fail: bool | None = None
    webhook_url: str | None = None
    enabled: bool | None = None


class OnlineEvalRuleInfo(BaseModel):
    id: str
    project_id: str = "default"
    name: str
    service_name: str = "*"
    sample_rate: float = 1.0
    judge_template_id: str
    auto_enqueue_on_fail: bool = True
    webhook_url: str = ""
    enabled: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class EvalScheduleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    agent_id: str
    dataset_ids: list[str] = Field(..., min_length=1)
    interval_minutes: int = Field(default=60, ge=1, le=10080)
    repeat_k: int = Field(default=1, ge=1, le=5)
    grader_mode: Literal["rules", "hybrid"] = "rules"
    judge_template_ids: list[str] = Field(default_factory=list)
    webhook_url: str = ""
    alert_on_fail_only: bool = True
    enabled: bool = True


class EvalScheduleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    dataset_ids: list[str] | None = None
    interval_minutes: int | None = Field(default=None, ge=1, le=10080)
    repeat_k: int | None = Field(default=None, ge=1, le=5)
    grader_mode: Literal["rules", "hybrid"] | None = None
    judge_template_ids: list[str] | None = None
    webhook_url: str | None = None
    alert_on_fail_only: bool | None = None
    enabled: bool | None = None


class EvalScheduleInfo(BaseModel):
    id: str
    project_id: str = "default"
    name: str
    agent_id: str
    dataset_ids: list[str]
    interval_minutes: int = 60
    repeat_k: int = 1
    grader_mode: Literal["rules", "hybrid"] = "rules"
    judge_template_ids: list[str] = Field(default_factory=list)
    webhook_url: str = ""
    alert_on_fail_only: bool = True
    enabled: bool = True
    last_run_at: datetime | None = None
    last_run_id: str | None = None
    last_status: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class PairwiseItem(BaseModel):
    case_key: str = ""
    case_id: str
    dataset_id: str = ""
    case_title: str
    winner: Literal["A", "B", "tie"]
    reason: str
    position_bias_detected: bool = False
    baseline_passed: bool
    current_passed: bool


class PairwiseCompareResponse(BaseModel):
    baseline_run_id: str
    current_run_id: str
    total_compared: int
    a_wins: int
    b_wins: int
    ties: int
    position_bias_count: int = 0
    b_win_rate: float
    p_value: float = 1.0
    statistically_significant: bool = False
    sample_size_warning: str = ""
    items: list[PairwiseItem]


class PromptTemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    label: Literal["draft", "staging", "production"] = "staging"
    system_prompt: str = Field(..., min_length=1)
    model: str = ""
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    description: str = ""


class PromptTemplateInfo(BaseModel):
    id: str
    project_id: str = "default"
    name: str
    version: int = 1
    label: str = "staging"
    system_prompt: str
    model: str = ""
    temperature: float = 0.0
    description: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class PlaygroundRunRequest(BaseModel):
    agent_id: str
    user_prompt: str = Field(..., min_length=1)
    system_prompt: str = ""
    model: str = ""
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)


class PlaygroundRunResponse(BaseModel):
    agent_id: str
    answer: str
    latency_ms: float
    total_tokens: int
    estimated_cost_usd: float
    spans: list[SpanRecord] = Field(default_factory=list)
    error: str | None = None


class MatrixCompareRequest(BaseModel):
    run_ids: list[str] = Field(..., min_length=2, max_length=6)


class ProjectCreate(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""


class ProjectInfo(BaseModel):
    id: str
    name: str
    description: str = ""
    created_at: datetime = Field(default_factory=utc_now)
