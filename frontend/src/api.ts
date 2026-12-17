import type {
  AgentItem,
  AgentTestResponse,
  AnnotationInfo,
  AnnotationQueueResponse,
  AnnotationVerdict,
  DatasetInfo,
  DatasetSnapshotSummary,
  DiagnoseResponse,
  EnvironmentSpec,
  EvalRunInfo,
  EvalScheduleInfo,
  HealthResponse,
  IngestedTraceInfo,
  JudgeCalibrationExample,
  JudgeScoreType,
  JudgeTemplateInfo,
  LlmSettingsInfo,
  MatrixCompareResponse,
  OnlineEvalRuleInfo,
  OtlpAnalyticsResponse,
  OtlpThreadInfo,
  PairwiseCompareResponse,
  PlaygroundRunResponse,
  ProjectInfo,
  PromptTemplateInfo,
  ProtocolType,
  RunDiffResponse,
  RunStatusResponse,
  StateVerifierSpec,
  UserRole,
} from './types';

const TOKEN_STORAGE_KEY = 'eval_hub_bearer_token';
let _activeProjectId = '';
let _authToken = typeof window !== 'undefined' ? window.localStorage.getItem(TOKEN_STORAGE_KEY) || '' : '';
let _onAuthRequired: (() => void) | null = null;

export function setApiProjectId(projectId: string) {
  _activeProjectId = projectId || '';
}

export function getAuthToken(): string {
  return _authToken;
}

export function setAuthToken(token: string) {
  _authToken = token.trim();
  if (typeof window !== 'undefined') {
    if (_authToken) window.localStorage.setItem(TOKEN_STORAGE_KEY, _authToken);
    else window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function setOnAuthRequired(handler: (() => void) | null) {
  _onAuthRequired = handler;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const extraHeaders: Record<string, string> = {};
  if (_activeProjectId && _activeProjectId !== 'default') {
    extraHeaders['X-Project-Id'] = _activeProjectId;
  }
  if (_authToken) {
    extraHeaders['Authorization'] = `Bearer ${_authToken}`;
  }
  const resp = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...extraHeaders, ...(init?.headers || {}) },
    ...init,
  });
  if (resp.status === 401 || resp.status === 403) {
    if (_onAuthRequired) _onAuthRequired();
  }
  if (!resp.ok) {
    let msg = `${resp.status} ${resp.statusText}`;
    try {
      const data = await resp.json();
      if (data?.detail) msg = String(data.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export const evalApi = {
  health: () => request<HealthResponse>('/api/health'),
  authMe: () => request<{ auth_required: boolean; role: UserRole }>('/api/auth/me'),
  createSseTicket: () => request<{ ticket: string; expires_in: number }>('/api/auth/sse-ticket', { method: 'POST' }),

  listAgents: () => request<{ items: AgentItem[] }>('/api/agents'),
  createAgent: (payload: {
    name: string;
    description: string;
    protocol: ProtocolType;
    endpoint: string;
    config: Record<string, unknown>;
    default_dataset_ids: string[];
  }) => request<AgentItem>('/api/agents', { method: 'POST', body: JSON.stringify(payload) }),
  updateAgent: (
    id: string,
    payload: {
      name: string;
      description: string;
      protocol: ProtocolType;
      endpoint: string;
      config: Record<string, unknown>;
      dataset_ids: string[];
    },
  ) => request<AgentItem>(`/api/agents/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteAgent: (id: string) => request<{ deleted: boolean }>(`/api/agents/${id}`, { method: 'DELETE' }),
  testAgent: (id: string) => request<AgentTestResponse>(`/api/agents/${id}/test`, { method: 'POST' }),

  listDatasets: (includeCases = true) => request<{ items: DatasetInfo[] }>(`/api/datasets?include_cases=${includeCases}`),
  getDataset: (id: string) => request<DatasetInfo>(`/api/datasets/${id}`),
  deleteDataset: (id: string) => request<{ deleted: boolean }>(`/api/datasets/${id}`, { method: 'DELETE' }),
  cloneDataset: (id: string, payload: { new_name?: string; bind_agent_ids?: string[] }) =>
    request<DatasetInfo>(`/api/datasets/${id}/clone`, { method: 'POST', body: JSON.stringify(payload) }),
  importRawDataset: (payload: {
    name: string;
    content: string;
    filename: string;
    bound_agent_ids: string[];
  }) => request<DatasetInfo>('/api/datasets/import-raw', { method: 'POST', body: JSON.stringify(payload) }),
  bindDataset: (datasetId: string, agentId: string, bound: boolean) =>
    request<DatasetInfo>(`/api/datasets/${datasetId}/bind`, {
      method: 'POST',
      body: JSON.stringify({ agent_id: agentId, bound }),
    }),
  generateCases: (payload: { agent_id: string; focus: string; count: number; source_text?: string; save_as_draft?: boolean }) =>
    request<DatasetInfo>('/api/eval-agent/generate-cases', { method: 'POST', body: JSON.stringify(payload) }),
  getLlmSettings: () => request<LlmSettingsInfo>('/api/settings/llm'),
  updateLlmSettings: (payload: { api_base?: string; api_key?: string; model?: string }) =>
    request<LlmSettingsInfo>('/api/settings/llm', { method: 'PUT', body: JSON.stringify(payload) }),

  listRuns: (agentId?: string, limit = 50) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (agentId) qs.set('agent_id', agentId);
    return request<{ items: EvalRunInfo[] }>(`/api/runs?${qs.toString()}`);
  },
  launchRun: (payload: {
    agent_id: string;
    dataset_ids: string[];
    repeat_k: number;
    grader_mode: 'rules' | 'hybrid';
    judge_template_ids?: string[];
    label?: string;
    system_prompt_override?: string;
  }) => request<EvalRunInfo>('/api/runs', { method: 'POST', body: JSON.stringify(payload) }),
  cancelRun: (runId: string) => request<{ cancelled: boolean; run_id: string }>(`/api/runs/${runId}/cancel`, { method: 'POST' }),
  getRun: (runId: string) => request<EvalRunInfo>(`/api/runs/${runId}`),
  getRunStatus: (runId: string) => request<RunStatusResponse>(`/api/runs/${runId}/status`),
  getRunDiff: (runId: string, baselineId?: string) => {
    const qs = baselineId ? `?baseline_id=${encodeURIComponent(baselineId)}` : '';
    return request<RunDiffResponse>(`/api/runs/${runId}/diff${qs}`);
  },
  getReportUrl: (runId: string, format: 'markdown' | 'csv') =>
    `/api/runs/${encodeURIComponent(runId)}/report?format=${format}`,
  diagnoseRun: (runId: string) =>
    request<DiagnoseResponse>(`/api/eval-agent/diagnose/${runId}`, { method: 'POST' }),

  listJudges: () => request<{ items: JudgeTemplateInfo[] }>('/api/judges'),
  createJudge: (payload: {
    name: string;
    description: string;
    score_type: JudgeScoreType;
    pass_threshold: number;
    system_prompt: string;
    model?: string;
  }) => request<JudgeTemplateInfo>('/api/judges', { method: 'POST', body: JSON.stringify(payload) }),
  updateJudge: (
    id: string,
    payload: {
      name?: string;
      description?: string;
      score_type?: JudgeScoreType;
      pass_threshold?: number;
      system_prompt?: string;
      model?: string;
    },
  ) => request<JudgeTemplateInfo>(`/api/judges/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  calibrateJudge: (id: string, example: JudgeCalibrationExample) =>
    request<JudgeTemplateInfo>(`/api/judges/${id}/calibrate`, { method: 'POST', body: JSON.stringify(example) }),
  deleteJudge: (id: string) => request<{ deleted: boolean }>(`/api/judges/${id}`, { method: 'DELETE' }),

  getAnnotationQueue: (params?: { runId?: string; agentId?: string; status?: 'all' | 'unreviewed' | 'reviewed' | 'disagreed' }) => {
    const qs = new URLSearchParams();
    if (params?.runId) qs.set('run_id', params.runId);
    if (params?.agentId) qs.set('agent_id', params.agentId);
    if (params?.status) qs.set('status', params.status);
    return request<AnnotationQueueResponse>(`/api/annotations/queue?${qs.toString()}`);
  },
  annotateResult: (
    resultId: string,
    payload: { verdict: AnnotationVerdict; score?: number | null; labels: string[]; comment: string; reviewer?: string },
  ) => request<AnnotationInfo>(`/api/results/${resultId}/annotate`, { method: 'POST', body: JSON.stringify(payload) }),
  promoteResultToDataset: (
    resultId: string,
    payload: {
      dataset_id?: string | null;
      new_dataset_name?: string;
      expected_summary?: string;
      expected_anchors?: string[];
      forbidden_terms?: string[];
      expect_refusal?: boolean;
      assertions?: Record<string, unknown>;
      outcome_verifiers?: StateVerifierSpec[];
      hard_gate?: boolean;
    },
  ) => request<DatasetInfo>(`/api/results/${resultId}/promote-to-dataset`, { method: 'POST', body: JSON.stringify(payload) }),

  listIngestedTraces: (limit = 50) =>
    request<{ items: IngestedTraceInfo[] }>(`/api/otel/traces?limit=${limit}`),

  addDatasetCase: (
    datasetId: string,
    payload: {
      id?: string;
      title?: string;
      dimension?: string;
      actor?: string;
      prompt: string;
      expected_summary?: string;
      hard_gate?: boolean;
      status?: 'active' | 'draft';
      assertions?: Record<string, unknown>;
      environment?: EnvironmentSpec | null;
      outcome_verifiers?: StateVerifierSpec[];
    },
  ) => request<DatasetInfo>(`/api/datasets/${datasetId}/cases`, { method: 'POST', body: JSON.stringify(payload) }),
  updateDatasetCase: (
    datasetId: string,
    caseId: string,
    payload: {
      title?: string;
      prompt?: string;
      expected_summary?: string;
      hard_gate?: boolean;
      status?: 'active' | 'draft';
      assertions?: Record<string, unknown>;
      environment?: EnvironmentSpec | null;
      outcome_verifiers?: StateVerifierSpec[];
    },
  ) => request<DatasetInfo>(`/api/datasets/${datasetId}/cases/${encodeURIComponent(caseId)}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteDatasetCase: (datasetId: string, caseId: string) =>
    request<DatasetInfo>(`/api/datasets/${datasetId}/cases/${encodeURIComponent(caseId)}`, { method: 'DELETE' }),

  pairwiseCompareRuns: (runId: string, baselineId?: string) => {
    const qs = baselineId ? `?baseline_id=${encodeURIComponent(baselineId)}` : '';
    return request<PairwiseCompareResponse>(`/api/runs/${runId}/pairwise${qs}`, { method: 'POST' });
  },

  listOnlineRules: () => request<{ items: OnlineEvalRuleInfo[] }>('/api/online-rules'),
  createOnlineRule: (payload: {
    name: string;
    service_name: string;
    sample_rate: number;
    judge_template_id: string;
    auto_enqueue_on_fail: boolean;
    webhook_url: string;
    enabled?: boolean;
  }) => request<OnlineEvalRuleInfo>('/api/online-rules', { method: 'POST', body: JSON.stringify(payload) }),
  updateOnlineRule: (id: string, payload: Partial<OnlineEvalRuleInfo>) =>
    request<OnlineEvalRuleInfo>(`/api/online-rules/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteOnlineRule: (id: string) => request<{ deleted: boolean }>(`/api/online-rules/${id}`, { method: 'DELETE' }),

  listSchedules: () => request<{ items: EvalScheduleInfo[] }>('/api/schedules'),
  createSchedule: (payload: {
    name: string;
    agent_id: string;
    dataset_ids: string[];
    interval_minutes: number;
    repeat_k?: number;
    grader_mode?: 'rules' | 'hybrid';
    webhook_url?: string;
    alert_on_fail_only?: boolean;
  }) => request<EvalScheduleInfo>('/api/schedules', { method: 'POST', body: JSON.stringify(payload) }),
  updateSchedule: (id: string, payload: Partial<EvalScheduleInfo>) =>
    request<EvalScheduleInfo>(`/api/schedules/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteSchedule: (id: string) => request<{ deleted: boolean }>(`/api/schedules/${id}`, { method: 'DELETE' }),
  triggerSchedule: (id: string) => request<EvalRunInfo>(`/api/schedules/${id}/trigger`, { method: 'POST' }),

  listPrompts: () => request<{ items: PromptTemplateInfo[] }>('/api/prompts'),
  createPrompt: (payload: { name: string; label?: 'draft' | 'staging' | 'production'; system_prompt: string; model?: string; temperature?: number; description?: string }) =>
    request<PromptTemplateInfo>('/api/prompts', { method: 'POST', body: JSON.stringify(payload) }),
  deletePrompt: (id: string) => request<{ deleted: boolean }>(`/api/prompts/${id}`, { method: 'DELETE' }),
  runPlayground: (payload: { agent_id: string; user_prompt: string; system_prompt?: string; model?: string; temperature?: number }) =>
    request<PlaygroundRunResponse>('/api/playground/run', { method: 'POST', body: JSON.stringify(payload) }),

  matrixCompareRuns: (runIds: string[]) =>
    request<MatrixCompareResponse>('/api/runs/matrix', { method: 'POST', body: JSON.stringify({ run_ids: runIds }) }),
  listOtlpThreads: (limit = 50) =>
    request<{ items: OtlpThreadInfo[] }>(`/api/otel/threads?limit=${limit}`),
  listProjects: () => request<{ items: ProjectInfo[] }>('/api/projects'),
  createProject: (payload: { name: string; description?: string }) =>
    request<ProjectInfo>('/api/projects', { method: 'POST', body: JSON.stringify(payload) }),
  listDatasetSnapshots: (datasetId: string) =>
    request<{ items: DatasetSnapshotSummary[] }>(`/api/datasets/${datasetId}/snapshots`),
  getOtlpAnalytics: (days = 7) =>
    request<OtlpAnalyticsResponse>(`/api/otel/analytics?days=${days}`),
};
