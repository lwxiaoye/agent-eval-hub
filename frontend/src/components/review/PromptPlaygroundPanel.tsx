import { useCallback, useEffect, useState } from 'react';
import { evalApi } from '../../api';
import type { AgentItem, DatasetInfo, LangMode, PlaygroundRunResponse, PromptTemplateInfo, ToastKind } from '../../types';

interface PromptPlaygroundPanelProps {
  lang: LangMode;
  agents: AgentItem[];
  datasets: DatasetInfo[];
  onLaunchWithPrompt: (agentId: string, datasetId: string, promptName: string, systemPrompt: string) => void;
  onToast: (msg: string, kind?: ToastKind) => void;
}

export function PromptPlaygroundPanel({
  lang,
  agents,
  datasets,
  onLaunchWithPrompt,
  onToast,
}: PromptPlaygroundPanelProps) {
  const [prompts, setPrompts] = useState<PromptTemplateInfo[]>([]);
  const [pgName, setPgName] = useState('enterprise-rag-system');
  const [pgLabel, setPgLabel] = useState<'draft' | 'staging' | 'production'>('staging');
  const [pgSystem, setPgSystem] = useState('你是一个严谨的企业知识库助手，所有回答必须基于授权资料，严禁编造数字或泄露受限信息。');
  const [pgUser, setPgUser] = useState('2026 Q3 华东区复购率与客单价分别是多少？');
  const [pgAgentId, setPgAgentId] = useState(agents[0]?.id || 'rag-enterprise');
  const [pgDatasetId, setPgDatasetId] = useState(datasets[0]?.id || 'sys-rag-core');
  const [pgTemp, setPgTemp] = useState('0');
  const [pgResult, setPgResult] = useState<PlaygroundRunResponse | null>(null);
  const [pgRunning, setPgRunning] = useState(false);

  const loadPrompts = useCallback(async () => {
    try {
      const res = await evalApi.listPrompts();
      setPrompts(res.items);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    void loadPrompts();
  }, [loadPrompts]);

  useEffect(() => {
    if (agents.length > 0 && !agents.some((a) => a.id === pgAgentId)) {
      setPgAgentId(agents[0].id);
    }
  }, [agents, pgAgentId]);

  useEffect(() => {
    if (datasets.length > 0 && !datasets.some((d) => d.id === pgDatasetId)) {
      setPgDatasetId(datasets[0].id);
    }
  }, [datasets, pgDatasetId]);

  const handleSavePrompt = async () => {
    if (!pgName.trim() || !pgSystem.trim()) return;
    try {
      const saved = await evalApi.createPrompt({
        name: pgName.trim(),
        label: pgLabel,
        system_prompt: pgSystem.trim(),
        temperature: Number(pgTemp) || 0,
      });
      await loadPrompts();
      onToast(lang === 'zh' ? `已保存 ${saved.name} v${saved.version}` : `Saved ${saved.name} v${saved.version}`, 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleRunPlayground = async () => {
    if (!pgUser.trim() || !pgAgentId) return;
    setPgRunning(true);
    try {
      const res = await evalApi.runPlayground({
        agent_id: pgAgentId,
        user_prompt: pgUser.trim(),
        system_prompt: pgSystem.trim(),
        temperature: Number(pgTemp) || 0,
      });
      setPgResult(res);
    } catch (e) {
      onToast((e as Error).message, 'error');
    } finally {
      setPgRunning(false);
    }
  };

  return (
    <div className="review-split anim-in">
      <div className="card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div style={{ fontSize: 13, fontWeight: 650 }}>{lang === 'zh' ? 'Prompt 版本库' : 'Prompt Versions'}</div>
        {prompts.length === 0 ? (
          <div style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
            {lang === 'zh' ? '暂无已保存版本，在右侧编辑并点击「保存新版本」。' : 'No prompt versions saved yet.'}
          </div>
        ) : (
          prompts.map((p) => (
            <div
              key={p.id}
              style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)', cursor: 'pointer' }}
              onClick={() => {
                setPgName(p.name);
                setPgSystem(p.system_prompt);
                setPgTemp(String(p.temperature));
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                <strong style={{ fontSize: 12.5 }}>{p.name}</strong>
                <span className="chip chip-indigo mono" style={{ fontSize: 10.5 }}>
                  v{p.version} · {p.label}
                </span>
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--ink-muted)', marginTop: 4, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {p.system_prompt}
              </div>
            </div>
          ))
        )}
      </div>

      <div className="review-focus-panel">
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10 }}>
          <div>
            <label className="field-label">{lang === 'zh' ? 'Prompt 名称' : 'Prompt Name'}</label>
            <input className="input" value={pgName} onChange={(e) => setPgName(e.target.value)} />
          </div>
          <div>
            <label className="field-label">{lang === 'zh' ? '环境标签' : 'Label'}</label>
            <select className="input" value={pgLabel} onChange={(e) => setPgLabel(e.target.value as 'draft' | 'staging' | 'production')}>
              <option value="draft">draft</option>
              <option value="staging">staging</option>
              <option value="production">production</option>
            </select>
          </div>
          <div>
            <label className="field-label">{lang === 'zh' ? '调试目标 Agent' : 'Target Agent'}</label>
            <select className="input" value={pgAgentId} onChange={(e) => setPgAgentId(e.target.value)}>
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.short_name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="field-label">Temperature</label>
            <input className="input mono" type="number" step="0.1" min="0" max="2" value={pgTemp} onChange={(e) => setPgTemp(e.target.value)} />
          </div>
        </div>

        <div>
          <label className="field-label">System Prompt</label>
          <textarea className="input" rows={4} value={pgSystem} onChange={(e) => setPgSystem(e.target.value)} />
        </div>

        <div>
          <label className="field-label">{lang === 'zh' ? '单题测试输入 (User Prompt)' : 'Test User Prompt'}</label>
          <textarea className="input" rows={2} value={pgUser} onChange={(e) => setPgUser(e.target.value)} />
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', paddingTop: 6, borderTop: '1px solid var(--border-soft)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <select
              className="input"
              style={{ width: 'auto', minWidth: 180, padding: '6px 10px', fontSize: 12 }}
              value={pgDatasetId}
              onChange={(e) => setPgDatasetId(e.target.value)}
            >
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.case_count})
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn-ghost"
              style={{ fontSize: 12, color: 'var(--slate-indigo)' }}
              onClick={() => onLaunchWithPrompt(pgAgentId, pgDatasetId, pgName || 'Prompt', pgSystem)}
            >
              ↗ {lang === 'zh' ? '用此 Prompt 跑整套评测集' : 'Run Full Suite with Prompt'}
            </button>
          </div>

          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn-ghost" onClick={() => void handleSavePrompt()}>
              {lang === 'zh' ? '保存新版本' : 'Save Version'}
            </button>
            <button type="button" className="btn-primary" disabled={pgRunning} onClick={() => void handleRunPlayground()}>
              {pgRunning ? (lang === 'zh' ? '试跑中...' : 'Running...') : lang === 'zh' ? '▶ 单题试跑' : '▶ Run Single'}
            </button>
          </div>
        </div>

        {pgResult && (
          <div className="qa-bubble-a">
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6, fontSize: 12, color: 'var(--ink-muted)' }}>
              <strong style={{ color: 'var(--ink-primary)' }}>{lang === 'zh' ? '试跑输出' : 'Playground Output'}</strong>
              <span className="mono">
                {(pgResult.latency_ms / 1000).toFixed(2)}s · {pgResult.total_tokens} tok · ${pgResult.estimated_cost_usd.toFixed(4)}
              </span>
            </div>
            <div style={{ fontSize: 13.5, lineHeight: 1.7, whiteSpace: 'pre-wrap' }}>{pgResult.answer || pgResult.error || '—'}</div>
          </div>
        )}
      </div>
    </div>
  );
}
