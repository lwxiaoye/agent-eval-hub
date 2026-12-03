import type {
  AgentItem,
  AgentTestResponse,
  AnnotationInfo,
  AnnotationQueueResponse,
  AnnotationVerdict,
  DatasetInfo,
  DiagnoseResponse,
  EvalRunInfo,
  HealthResponse,
  IngestedTraceInfo,
  JudgeScoreType,
  JudgeTemplateInfo,
  ProtocolType,
  RunDiffResponse,
  RunStatusResponse,
} from './types';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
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

  listDatasets: () => request<{ items: DatasetInfo[] }>('/api/datasets'),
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
  generateCases: (payload: { agent_id: string; focus: string; count: number }) =>
    request<DatasetInfo>('/api/eval-agent/generate-cases', { method: 'POST', body: JSON.stringify(payload) }),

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
  }) => request<EvalRunInfo>('/api/runs', { method: 'POST', body: JSON.stringify(payload) }),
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
    payload: { dataset_id?: string | null; new_dataset_name?: string; expected_summary?: string; expected_anchors?: string[]; hard_gate?: boolean },
  ) => request<DatasetInfo>(`/api/results/${resultId}/promote-to-dataset`, { method: 'POST', body: JSON.stringify(payload) }),

  listIngestedTraces: (limit = 50) =>
    request<{ items: IngestedTraceInfo[] }>(`/api/otel/traces?limit=${limit}`),
};
