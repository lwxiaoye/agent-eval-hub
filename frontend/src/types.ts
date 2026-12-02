export type ThemeMode = 'light' | 'dark';
export type LangMode = 'zh' | 'en';
export type ViewKey = 'overview' | 'datasets' | 'compare' | 'traces' | 'targets';
export type ProtocolType = 'demo_mock' | 'openai_compat' | 'http_generic' | 'mcp_server' | 'python_plugin';
export type AuthType = 'none' | 'bearer' | 'custom_header' | 'login_exchange';
export type ToastKind = 'info' | 'success' | 'error';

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
  value: number;
  hard_gate: boolean;
  reason: string;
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
  total_tokens: number;
  failure_category?: string | null;
  diagnosis: string;
  answer_preview: string;
  scores: ScoreItem[];
  spans: SpanRecord[];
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

export interface RunSummary {
  total_cases: number;
  passed_cases: number;
  pass_rate: number;
  hard_gates_total: number;
  hard_gates_passed: number;
  hard_gates_all_pass: boolean;
  avg_latency_ms: number;
  p50_latency_ms: number;
  p95_latency_ms: number;
  avg_steps: number;
  avg_tokens: number;
  failure_breakdown: Record<string, number>;
  dimension_metrics: DimensionMetric[];
  latency_split: LatencySplitItem[];
}

export interface EvalRunInfo {
  id: string;
  seq: number;
  agent_id: string;
  dataset_ids: string[];
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  progress: number;
  current_step: string;
  repeat_k: number;
  grader_mode: 'rules' | 'hybrid';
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
  assertions: Record<string, unknown>;
}

export interface DatasetInfo {
  id: string;
  name: string;
  description: string;
  origin: 'system' | 'custom';
  tags: string[];
  bound_agent_ids: string[];
  case_count: number;
  version: string;
  cases: EvalCase[];
}

export interface RunDiffItem {
  case_id: string;
  case_title: string;
  dataset_id: string;
  baseline_passed: boolean | null;
  current_passed: boolean;
  delta: 'fixed' | 'regression' | 'stable_pass' | 'still_fail' | 'new';
  latency_delta_ms: number;
  tokens_delta: number;
}

export interface RunDiffResponse {
  baseline_run_id: string;
  current_run_id: string;
  pass_rate_delta: number;
  avg_latency_delta_ms: number;
  fixed_count: number;
  regression_count: number;
  items: RunDiffItem[];
}

export interface DiagnoseResponse {
  run_id: string;
  agent_id: string;
  pass_rate: number;
  hard_gates_all_pass: boolean;
  failed_count: number;
  failure_breakdown: Record<string, number>;
  slowest_cases: Array<{ case_id: string; title: string; latency_ms: number }>;
  recommendations: string[];
}

export interface HealthResponse {
  status: string;
  database_dialect: string;
  judge_configured: boolean;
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
