import type {
  AgentItem,
  AgentTestResponse,
  DatasetInfo,
  DiagnoseResponse,
  EvalRunInfo,
  HealthResponse,
  ProtocolType,
  RunDiffResponse,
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

  launchRun: (payload: {
    agent_id: string;
    dataset_ids: string[];
    repeat_k: number;
    grader_mode: 'rules' | 'hybrid';
  }) => request<EvalRunInfo>('/api/runs', { method: 'POST', body: JSON.stringify(payload) }),
  getRun: (runId: string) => request<EvalRunInfo>(`/api/runs/${runId}`),
  getRunDiff: (runId: string) => request<RunDiffResponse>(`/api/runs/${runId}/diff`),
  diagnoseRun: (runId: string) =>
    request<DiagnoseResponse>(`/api/eval-agent/diagnose/${runId}`, { method: 'POST' }),
};
