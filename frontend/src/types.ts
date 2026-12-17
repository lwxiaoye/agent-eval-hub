export type ThemeMode = 'light' | 'dark';
export type LangMode = 'zh' | 'en';
export type ViewKey = 'overview' | 'datasets' | 'compare' | 'traces' | 'review' | 'targets';
export type ProtocolType = 'demo_mock' | 'openai_compat' | 'http_generic' | 'mcp_server' | 'python_plugin';
export type AuthType = 'none' | 'bearer' | 'custom_header' | 'login_exchange';
export type ToastKind = 'info' | 'success' | 'error';
export type UserRole = 'viewer' | 'reviewer' | 'admin';

export interface SandboxFile {
  path: string;
  content: string;
  encoding?: 'utf-8' | 'base64';
}

export interface EnvironmentSpec {
  enabled: boolean;
  image?: string;
  network_mode?: 'none' | 'sandbox_bridge';
  files?: SandboxFile[];
  setup_commands?: string[];
  mock_endpoints?: Array<Record<string, unknown>>;
  start_mock_server?: boolean;
  setup_hook_url?: string;
  teardown_hook_url?: string;
  timeout_s?: number;
}

export interface StateVerifierSpec {
  name: string;
  kind: 'file_exists' | 'file_regex' | 'sqlite_query' | 'cmd_exit_zero' | 'mock_audit_assert' | 'external_http_verify';
  hard_gate?: boolean;
  params: Record<string, unknown>;
}

export interface SpanRecord {
  span_id: string;
  parent_id?: string | null;
  name: string;
  kind: 'llm' | 'tool' | 'kb' | 'mem' | 'err' | 'other';
  start_ms: number;
  duration_ms: number;
  status: 'ok' | 'error';
  attributes?: Record<string, unknown>;
}

export interface ScoreItem {
  name: string;
  passed: boolean;
  status?: 'pass' | 'fail' | 'skipped' | 'error';
  value: number;
  hard_gate: boolean;
  reason: string;
}

export interface TrialRecord {
  trial_index: number;
  passed: boolean;
  hard_gate_passed: boolean;
  latency_ms: number;
  ttft_ms?: number | null;
  steps: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens: number;
  estimated_cost_usd?: number;
  failure_category?: string | null;
  diagnosis: string;
  answer: string;
  transcript?: Array<{ role: string; content: string; turn?: number; name?: string; step?: number }>;
  tool_calls: Array<Record<string, unknown>>;
  retrieved_chunks: Array<Record<string, unknown>>;
  scores: ScoreItem[];
  outcome_checks?: ScoreItem[];
  sandbox_audit?: Array<Record<string, unknown>>;
  spans: SpanRecord[];
}

export interface EvalResultRecord {
  id: string;
  run_id: string;
  dataset_id: string;
  case_id: string;
  case_title: string;
  dimension: string;
  passed: boolean;
  hard_gate_passed: boolean;
  pass_at_k: number;
  pass_pow_k: number;
  latency_ms: number;
  ttft_ms?: number | null;
  steps: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens: number;
  total_run_tokens?: number;
  estimated_cost_usd?: number;
  failure_category?: string | null;
  diagnosis: string;
  prompt?: string;
  answer_preview: string;
  full_answer?: string;
  transcript?: Array<{ role: string; content: string; turn?: number; name?: string; step?: number }>;
  tool_calls?: Array<Record<string, unknown>>;
  retrieved_chunks?: Array<Record<string, unknown>>;
  scores: ScoreItem[];
  outcome_checks?: ScoreItem[];
  sandbox_audit?: Array<Record<string, unknown>>;
  spans: SpanRecord[];
  trials?: TrialRecord[];
}

export interface DimensionMetric {
  dimension: string;
  pass_rate: number;
  avg_latency_ms: number;
  avg_tokens: number;
}

export interface LatencySplitItem {
  label: string;
  pct: number;
  kind: string;
}

export interface HardGateBreakdownItem {
  id: string;
  label: string;
  status: 'pass' | 'fail' | 'not_tested';
  passed: number;
  total: number;
}

export interface RunSummary {
  total_cases: number;
  passed_cases: number;
  pass_rate: number;
  pass_rate_ci_low?: number;
  pass_rate_ci_high?: number;
  avg_pass_at_k?: number;
  avg_pass_pow_k?: number;
  hard_gates_total: number;
  hard_gates_passed: number;
  hard_gates_all_pass: boolean;
  hard_gate_breakdown?: HardGateBreakdownItem[];
  sandbox_cases_total?: number;
  sandbox_cases_passed?: number;
  avg_latency_ms: number;
  p50_latency_ms: number;
  p95_latency_ms: number;
  avg_steps: number;
  avg_tokens: number;
  total_tokens?: number;
  total_run_tokens?: number;
  total_cost_usd?: number;
  avg_cost_usd?: number;
  failure_breakdown: Record<string, number>;
  dimension_metrics: DimensionMetric[];
  latency_split: LatencySplitItem[];
}

export interface EvalRunInfo {
  id: string;
  project_id?: string;
  seq: number;
  agent_id: string;
  dataset_ids: string[];
  dataset_snapshots?: Record<string, { version?: string; snapshot_id?: string; case_count?: number }>;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  progress: number;
  current_step: string;
  repeat_k: number;
  grader_mode: 'rules' | 'hybrid';
  judge_template_ids?: string[];
  baseline_run_id?: string | null;
  label: string;
  summary: RunSummary;
  created_at: string;
  finished_at?: string | null;
  results: EvalResultRecord[];
}

export interface BoundDatasetSummary {
  id: string;
  name: string;
  case_count: number;
  origin: 'system' | 'custom';
}

export interface AgentItem {
  id: string;
  project_id?: string;
  name: string;
  short_name: string;
  avatar: string;
  protocol: ProtocolType;
  endpoint: string;
  description: string;
  config: Record<string, unknown>;
  status: 'online' | 'degraded' | 'offline';
  auth_type: AuthType;
  auth_configured: boolean;
  auth_masked: string;
  bound_dataset_count: number;
  bound_dataset_ids: string[];
  bound_datasets: BoundDatasetSummary[];
  latest_run?: EvalRunInfo | null;
  recent_runs: EvalRunInfo[];
}

export interface EvalCase {
  id: string;
  dataset_id: string;
  title: string;
  dimension: string;
  actor: string;
  prompt: string;
  expected_summary: string;
  gate_label: string;
  hard_gate: boolean;
  status?: 'active' | 'draft';
  assertions: Record<string, unknown>;
  tools?: Array<Record<string, unknown>>;
  environment?: EnvironmentSpec | null;
  outcome_verifiers?: StateVerifierSpec[];
}

export interface DatasetInfo {
  id: string;
  project_id?: string;
  name: string;
  description: string;
  origin: 'system' | 'custom';
  tags: string[];
  bound_agent_ids: string[];
  case_count: number;
  version: string;
  cases: EvalCase[];
  warnings?: string[];
}

export interface RunStatusResponse {
  id: string;
  seq: number;
  agent_id: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  progress: number;
  current_step: string;
  label: string;
  summary: RunSummary;
  finished_at?: string | null;
}

export interface RunDiffItem {
  case_key?: string;
  case_id: string;
  case_title: string;
  dataset_id: string;
  baseline_passed: boolean | null;
  current_passed: boolean;
  delta: 'fixed' | 'regression' | 'stable_pass' | 'still_fail' | 'new';
  latency_delta_ms: number;
  tokens_delta: number;
  cost_delta_usd?: number;
  baseline_answer?: string;
  current_answer?: string;
  baseline_diagnosis?: string;
  current_diagnosis?: string;
}

export interface RunDiffResponse {
  baseline_run_id: string;
  current_run_id: string;
  pass_rate_delta: number;
  avg_latency_delta_ms: number;
  total_cost_delta_usd?: number;
  fixed_count: number;
  regression_count: number;
  mcnemar_p_value?: number;
  statistically_significant?: boolean;
  sample_size_warning?: string;
  items: RunDiffItem[];
}

export interface DiagnoseResponse {
  run_id: string;
  agent_id: string;
  mode?: 'llm_agent' | 'rule_based';
  model?: string;
  pass_rate: number;
  hard_gates_all_pass: boolean;
  failed_count: number;
  failure_breakdown: Record<string, number>;
  slowest_cases: Array<{ case_id: string; title: string; latency_ms: number }>;
  root_cause_summary?: string;
  recommendations: string[];
  suggested_system_prompt?: string;
}

export interface LlmSettingsInfo {
  configured: boolean;
  api_base: string;
  model: string;
  api_key_masked: string;
}

export interface HealthResponse {
  status: string;
  database_dialect: string;
  judge_configured: boolean;
  auth_required?: boolean;
  encryption_enabled?: boolean;
  sandbox_image?: string;
  version: string;
}

export interface AgentTestResponse {
  ok: boolean;
  status_code?: number;
  latency_ms?: number;
  endpoint?: string;
  auth_type?: string;
  auth_configured?: boolean;
  auth_ok?: boolean;
  error?: string;
}

export type JudgeScoreType = 'binary' | 'numeric_1_5';

export interface JudgeCalibrationExample {
  prompt: string;
  answer: string;
  expected_passed: boolean;
  reason?: string;
  source_result_id?: string;
}

export interface JudgeTemplateInfo {
  id: string;
  name: string;
  description: string;
  score_type: JudgeScoreType;
  pass_threshold: number;
  system_prompt: string;
  model: string;
  is_builtin: boolean;
  calibration_examples?: JudgeCalibrationExample[];
  created_at: string;
  updated_at: string;
}

export type AnnotationVerdict = 'pass' | 'fail' | 'unsure';

export interface AnnotationInfo {
  id: string;
  result_id: string;
  run_id: string;
  case_id: string;
  verdict: AnnotationVerdict;
  score?: number | null;
  labels: string[];
  comment: string;
  reviewer: string;
  created_at: string;
  updated_at: string;
}

export interface AnnotationQueueItem {
  result_id: string;
  source?: 'offline_run' | 'online_otlp';
  run_id: string;
  agent_id: string;
  dataset_id: string;
  case_id: string;
  case_title: string;
  dimension: string;
  auto_passed: boolean;
  hard_gate_passed: boolean;
  latency_ms: number;
  total_tokens: number;
  failure_category?: string | null;
  diagnosis: string;
  prompt: string;
  full_answer: string;
  scores: ScoreItem[];
  annotation?: AnnotationInfo | null;
  annotations?: AnnotationInfo[];
  disagreed: boolean;
}

export interface AnnotationAlignmentSummary {
  total_items: number;
  reviewed_count: number;
  unreviewed_count: number;
  agreed_count: number;
  disagreed_count: number;
  false_positive_count: number;
  false_negative_count: number;
  agreement_rate?: number | null;
  cohens_kappa?: number | null;
  precision?: number | null;
  recall?: number | null;
  f1?: number | null;
  unique_reviewers?: number;
}

export interface AnnotationQueueResponse {
  summary: AnnotationAlignmentSummary;
  items: AnnotationQueueItem[];
}

export interface IngestedTraceInfo {
  trace_id: string;
  service_name: string;
  agent_id?: string | null;
  run_id?: string | null;
  case_id?: string | null;
  session_id?: string | null;
  user_id?: string | null;
  root_span_name: string;
  status: 'ok' | 'error';
  total_duration_ms: number;
  total_tokens: number;
  estimated_cost_usd: number;
  online_passed?: boolean | null;
  online_scores?: ScoreItem[];
  spans: SpanRecord[];
  resource_attributes: Record<string, unknown>;
  created_at: string;
}

export interface OnlineEvalRuleInfo {
  id: string;
  name: string;
  service_name: string;
  sample_rate: number;
  judge_template_id: string;
  auto_enqueue_on_fail: boolean;
  webhook_url: string;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface EvalScheduleInfo {
  id: string;
  name: string;
  agent_id: string;
  dataset_ids: string[];
  interval_minutes: number;
  repeat_k: number;
  grader_mode: 'rules' | 'hybrid';
  judge_template_ids: string[];
  webhook_url: string;
  alert_on_fail_only: boolean;
  enabled: boolean;
  last_run_at?: string | null;
  last_run_id?: string | null;
  last_status: string;
  created_at: string;
}

export interface PairwiseItem {
  case_key?: string;
  case_id: string;
  dataset_id?: string;
  case_title: string;
  winner: 'A' | 'B' | 'tie';
  reason: string;
  position_bias_detected?: boolean;
  baseline_passed: boolean;
  current_passed: boolean;
}

export interface PairwiseCompareResponse {
  baseline_run_id: string;
  current_run_id: string;
  total_compared: number;
  a_wins: number;
  b_wins: number;
  ties: number;
  position_bias_count?: number;
  b_win_rate: number;
  p_value?: number;
  statistically_significant?: boolean;
  sample_size_warning?: string;
  items: PairwiseItem[];
}

export interface PromptTemplateInfo {
  id: string;
  name: string;
  version: number;
  label: string;
  system_prompt: string;
  model: string;
  temperature: number;
  description: string;
  created_at: string;
}

export interface PlaygroundRunResponse {
  agent_id: string;
  answer: string;
  latency_ms: number;
  total_tokens: number;
  estimated_cost_usd: number;
  spans: SpanRecord[];
  error?: string | null;
}

export interface MatrixCompareResponse {
  columns: Array<{
    run_id: string;
    agent_id: string;
    label: string;
    pass_rate: number;
    hard_gates_all_pass: boolean;
    p95_latency_ms: number;
    total_cost_usd: number;
    total_cases: number;
  }>;
  rows: Array<{
    case_key?: string;
    dataset_id?: string;
    case_id: string;
    case_title: string;
    cells: Record<string, { passed: boolean; latency_ms: number; cost_usd: number; diagnosis: string } | null>;
  }>;
}

export interface OtlpThreadInfo {
  session_id: string;
  service_name: string;
  trace_count: number;
  total_duration_ms: number;
  total_tokens: number;
  total_cost_usd: number;
  error_count: number;
  latest_at: string;
  traces: IngestedTraceInfo[];
}

export interface ProjectInfo {
  id: string;
  name: string;
  description: string;
  created_at: string;
}

export interface DatasetSnapshotSummary {
  id: string;
  dataset_id: string;
  version: string;
  case_count: number;
  created_at: string;
}

export interface OtlpAnalyticsResponse {
  days: number;
  total_traces: number;
  error_count: number;
  error_rate: number;
  avg_latency_ms: number;
  total_cost_usd: number;
  online_eval_count: number;
  online_pass_rate?: number | null;
  daily_series: Array<{
    date: string;
    traces: number;
    errors: number;
    cost_usd: number;
    avg_latency_ms: number;
  }>;
}
