import { useRef, useState } from 'react';
import { evalApi } from '../api';
import type { AgentItem, AuthType, DatasetInfo, LangMode, ProtocolType, ToastKind } from '../types';
import { CheckSvg } from './Icons';

const ENDPOINT_PLACEHOLDERS: Record<ProtocolType, string> = {
  http_generic: 'https://your-agent.example.com/v1/chat',
  openai_compat: 'https://api.openai.com/v1/chat/completions（或只填 .../v1）',
  mcp_server: 'https://your-mcp.example.com/mcp',
  demo_mock: 'demo://local-simulator',
  python_plugin: '',
};

interface AgentModalProps {
  lang: LangMode;
  agent: AgentItem | null;
  initialError?: string | null;
  datasets: DatasetInfo[];
  onClose: () => void;
  onSaved: (savedId: string) => Promise<void>;
  onDeleted: () => Promise<void>;
  onToast: (msg: string, kind?: ToastKind) => void;
}

export function AgentModal({
  lang,
  agent,
  initialError,
  datasets,
  onClose,
  onSaved,
  onDeleted,
  onToast,
}: AgentModalProps) {
  const cfg = (agent?.config || {}) as Record<string, unknown>;
  const [agentId, setAgentId] = useState<string | null>(agent?.id ?? null);
  const [name, setName] = useState(agent?.name ?? '');
  const [description, setDescription] = useState(agent?.description ?? '');
  const [protocol, setProtocol] = useState<ProtocolType>(agent?.protocol ?? 'http_generic');
  const [endpoint, setEndpoint] = useState(agent?.endpoint ?? '');
  const [modelName, setModelName] = useState(String(cfg.model || ''));
  const [promptField, setPromptField] = useState(String(cfg.prompt_field || 'message'));
  const [answerField, setAnswerField] = useState(String(cfg.answer_field || ''));
  const [cancelEndpoint, setCancelEndpoint] = useState(String(cfg.cancel_endpoint || ''));
  const [systemPrompt, setSystemPrompt] = useState(String(cfg.system_prompt || ''));
  const [slaP95Ms, setSlaP95Ms] = useState(cfg.sla_p95_ms ? String(cfg.sla_p95_ms) : '4000');
  const [qpsLimit, setQpsLimit] = useState(cfg.qps_limit ? String(cfg.qps_limit) : '');
  const [timeoutS, setTimeoutS] = useState(cfg.timeout_s ? String(cfg.timeout_s) : '60');
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [sseMode, setSseMode] = useState(Boolean(cfg.sse));
  const [toolName, setToolName] = useState(String(cfg.tool_name || 'ask_agent'));
  const [authType, setAuthType] = useState<AuthType>(agent?.auth_type ?? 'bearer');
  const [authHeader, setAuthHeader] = useState(String(cfg.auth_header || 'X-API-Key'));
  const [apiKey, setApiKey] = useState('');
  const [loginUrl, setLoginUrl] = useState(String(cfg.login_url || ''));
  const [loginUsername, setLoginUsername] = useState(String(cfg.login_username || ''));
  const [loginPassword, setLoginPassword] = useState('');
  const [authConfigured, setAuthConfigured] = useState(Boolean(agent?.auth_configured));
  const [authMasked, setAuthMasked] = useState(agent?.auth_masked ?? '');
  const [datasetIds, setDatasetIds] = useState<string[]>(
    agent ? [...agent.bound_dataset_ids] : ['sys-rag-core'],
  );
  const [testResult, setTestResult] = useState<{ ok: boolean; detail: string } | null>(
    initialError ? { ok: false, detail: initialError } : null,
  );
  const [saving, setSaving] = useState(false);
  const backdropDownRef = useRef(false);

  const switchProtocol = (next: ProtocolType) => {
    setProtocol(next);
    if (next === 'demo_mock') {
      if (!endpoint.trim()) setEndpoint('demo://local-simulator');
      setAuthType('none');
    } else if (endpoint.trim() === 'demo://local-simulator') {
      setEndpoint('');
    }
  };

  const toggleDataset = (id: string) => {
    setDatasetIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const buildConfig = () => {
    const out: Record<string, unknown> = { auth_type: authType };
    if (protocol === 'openai_compat' && modelName.trim()) {
      out.model = modelName.trim();
    } else if (protocol === 'http_generic') {
      out.prompt_field = promptField.trim() || 'message';
      if (answerField.trim()) out.answer_field = answerField.trim();
      if (cancelEndpoint.trim()) out.cancel_endpoint = cancelEndpoint.trim();
      out.sse = sseMode;
    } else if (protocol === 'mcp_server' && toolName.trim()) {
      out.tool_name = toolName.trim();
    }
    if (systemPrompt.trim()) out.system_prompt = systemPrompt.trim();
    const slaVal = Number(slaP95Ms);
    if (Number.isFinite(slaVal) && slaVal > 0) out.sla_p95_ms = Math.round(slaVal);
    const qpsVal = Number(qpsLimit);
    if (qpsLimit.trim() && Number.isFinite(qpsVal) && qpsVal > 0) out.qps_limit = qpsVal;
    const toVal = Number(timeoutS);
    if (timeoutS.trim() && Number.isFinite(toVal) && toVal > 0) out.timeout_s = toVal;
    if (authType === 'bearer') {
      out.api_key = apiKey;
    } else if (authType === 'custom_header') {
      out.auth_header = authHeader || 'X-API-Key';
      out.api_key = apiKey;
    } else if (authType === 'login_exchange') {
      out.login_url = loginUrl;
      out.login_username = loginUsername;
      out.login_password = loginPassword;
    }
    return out;
  };

  const persist = async (keepOpen: boolean) => {
    if (!name.trim() || !endpoint.trim()) {
      onToast(lang === 'zh' ? '请填写 Agent 名称和对话地址' : 'Enter name and endpoint', 'error');
      return null;
    }
    setSaving(true);
    try {
      const payloadCfg = buildConfig();
      let saved: AgentItem;
      if (agentId) {
        saved = await evalApi.updateAgent(agentId, {
          name: name.trim(),
          description: description.trim(),
          protocol,
          endpoint: endpoint.trim(),
          config: payloadCfg,
          dataset_ids: datasetIds,
        });
      } else {
        saved = await evalApi.createAgent({
          name: name.trim(),
          description: description.trim(),
          protocol,
          endpoint: endpoint.trim(),
          config: payloadCfg,
          default_dataset_ids: datasetIds,
        });
        setAgentId(saved.id);
      }
      setAuthConfigured(Boolean(saved.auth_configured));
      setAuthMasked(saved.auth_masked || '');
      await onSaved(saved.id);
      if (!keepOpen) {
        onClose();
        onToast(lang === 'zh' ? `已保存「${name.trim()}」配置与鉴权设置` : `Saved "${name.trim()}"`, 'success');
      }
      return saved;
    } catch (e) {
      onToast((e as Error).message, 'error');
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleSaveAndVerify = async () => {
    const saved = await persist(true);
    if (!saved) return;
    try {
      const r = await evalApi.testAgent(saved.id);
      const ok = Boolean(r.ok);
      const detail = ok
        ? lang === 'zh'
          ? `连通与鉴权校验通过 · HTTP ${r.status_code || 200} · 延迟 ${r.latency_ms || 0}ms`
          : `HTTP ${r.status_code || 200} · ${r.latency_ms || 0}ms · Auth verified`
        : r.error || `HTTP ${r.status_code || '连接失败'}`;
      setTestResult({ ok, detail });
      onToast(
        ok
          ? lang === 'zh'
            ? '连通与鉴权检测通过'
            : 'Connection verified'
          : lang === 'zh'
            ? `检测未通过：${detail}`
            : `Failed: ${detail}`,
        ok ? 'success' : 'error',
      );
    } catch (e) {
      const detail = (e as Error).message;
      setTestResult({ ok: false, detail });
      onToast(lang === 'zh' ? `检测未通过：${detail}` : detail, 'error');
    }
  };

  const handleDelete = async () => {
    if (!agentId) return;
    try {
      await evalApi.deleteAgent(agentId);
      onClose();
      await onDeleted();
      onToast(lang === 'zh' ? '已删除该 Agent 配置' : 'Agent deleted', 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const authCards: Array<{ k: AuthType; title: string; sub: string }> = [
    { k: 'none', title: lang === 'zh' ? '无需鉴权' : 'No Auth', sub: lang === 'zh' ? '本地公开/模拟' : 'Open / Demo' },
    { k: 'bearer', title: 'Bearer Token', sub: 'Authorization' },
    { k: 'custom_header', title: lang === 'zh' ? '自定义 Header' : 'Custom Header', sub: 'X-API-Key / Token' },
    { k: 'login_exchange', title: lang === 'zh' ? '账号登录换签' : 'Login Exchange', sub: 'POST /login → JWT' },
  ];

  return (
    <div
      className="modal-wrap"
      onMouseDown={(e) => {
        backdropDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        if (backdropDownRef.current && e.target === e.currentTarget) onClose();
        backdropDownRef.current = false;
      }}
    >
      <div className="modal-box" style={{ width: 'min(720px, 95vw)' }} onClick={(e) => e.stopPropagation()}>
        <div style={{ padding: '18px 22px', borderBottom: '1px solid var(--border-soft)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="chip chip-indigo">
                {agentId ? (lang === 'zh' ? '编辑与鉴权配置' : 'EDIT & AUTH') : lang === 'zh' ? '接入新 Agent' : 'NEW AGENT'}
              </span>
              {agentId && (
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                  {agentId}
                </span>
              )}
            </div>
            <h3 style={{ margin: '5px 0 0', fontSize: 16.5, fontWeight: 700, letterSpacing: '-0.02em' }}>
              {agentId ? (lang === 'zh' ? `配置 · ${name || agent?.name}` : `Configure · ${name}`) : lang === 'zh' ? '接入新外部 Agent' : 'Connect New Agent'}
            </h3>
          </div>
          <button type="button" className="btn-ghost" onClick={onClose} style={{ padding: '5px 10px' }}>
            Esc ✕
          </button>
        </div>

        <div style={{ padding: '18px 22px', overflowY: 'auto', flex: 1, display: 'flex', flexDirection: 'column', gap: 16 }}>
          {testResult && (
            <div
              style={{
                padding: '11px 13px',
                borderRadius: 11,
                fontSize: 12.5,
                background: testResult.ok ? 'var(--jade-soft)' : 'var(--rose-soft)',
                color: testResult.ok ? 'var(--jade)' : 'var(--rose)',
              }}
            >
              <strong>{testResult.ok ? (lang === 'zh' ? '连通与鉴权校验通过' : 'Verified') : lang === 'zh' ? '校验未通过' : 'Verification Failed'}</strong>
              <div className="mono" style={{ fontSize: 11.5, marginTop: 3 }}>
                {testResult.detail}
              </div>
            </div>
          )}

          <div>
            <label className="field-label">1. {lang === 'zh' ? 'Agent 名称' : 'Agent Name'}</label>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder={lang === 'zh' ? '例如：企业智能问答中枢 / 客服工单 Agent' : 'e.g. Support Desk Agent'} />
          </div>

          <div>
            <label className="field-label">2. {lang === 'zh' ? '简介（说明业务定位与职责）' : 'Summary'}</label>
            <textarea className="textarea" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} placeholder={lang === 'zh' ? '一句话描述该 Agent 的核心能力与评测重点...' : 'Describe what this Agent does...'} />
          </div>

          <div>
            <label className="field-label">3. {lang === 'zh' ? '接入协议与对话地址' : 'Protocol & Endpoint'}</label>
            <div className="seg" style={{ width: '100%', display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', marginBottom: 9 }}>
              {(
                [
                  ['http_generic', 'HTTP'],
                  ['openai_compat', 'OpenAI'],
                  ['mcp_server', 'MCP'],
                  ['demo_mock', 'Demo'],
                ] as Array<[ProtocolType, string]>
              ).map(([code, lbl]) => (
                <button
                  key={code}
                  type="button"
                  className={`seg-btn ${protocol === code ? 'is-active' : ''}`}
                  style={{ minWidth: 0, padding: '5px 4px', fontSize: 12 }}
                  onClick={() => switchProtocol(code)}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <input
              className="input mono"
              value={endpoint}
              onChange={(e) => setEndpoint(e.target.value)}
              placeholder={ENDPOINT_PLACEHOLDERS[protocol]}
            />
            <div style={{ fontSize: 11.5, color: 'var(--ink-muted)', marginTop: 6, lineHeight: 1.5 }}>
              {protocol === 'http_generic' && (lang === 'zh'
                ? '直接填写线上 HTTPS/HTTP 对话接口（自动跟随重定向、支持嵌套 JSON 与 SSE 自动识别）。若测本机 Docker 宿主机服务，请用 host.docker.internal。'
                : 'Enter any online HTTPS/HTTP chat API (auto-follows redirects, parses nested JSON & SSE). Use host.docker.internal for local Docker host services.')}
              {protocol === 'openai_compat' && (lang === 'zh'
                ? '填写完整 /v1/chat/completions 或只填 Base URL（如 https://api.deepseek.com/v1，后端会自动补全路径），并填写下方模型名与 API Key。'
                : 'Enter full /v1/chat/completions or Base URL ending in /v1 (auto-completed), plus model name and API Key.')}
              {protocol === 'mcp_server' && (lang === 'zh'
                ? '填写线上 MCP Server HTTP 地址（支持下方鉴权头自动透传），默认调用 tools/call 的 ask_agent。'
                : 'Enter online MCP Server HTTP endpoint (auth headers forwarded automatically).')}
              {protocol === 'demo_mock' && (lang === 'zh'
                ? '内置零依赖本地模拟器，无需真实外部接口即可体验完整评测流程。'
                : 'Built-in zero-dependency local simulator for quick dry runs.')}
            </div>

            {protocol === 'openai_compat' && (
              <div style={{ marginTop: 10 }}>
                <label className="field-label">{lang === 'zh' ? '模型名称 (model)' : 'Model Name'}</label>
                <input
                  className="input mono"
                  value={modelName}
                  onChange={(e) => setModelName(e.target.value)}
                  placeholder="例如：gpt-4o-mini / deepseek-chat / qwen-plus"
                />
              </div>
            )}

            {protocol === 'http_generic' && (
              <div className="grid-2" style={{ gap: 10, marginTop: 10, alignItems: 'end' }}>
                <div>
                  <label className="field-label">{lang === 'zh' ? '请求输入字段名（可选，默认 message）' : 'Prompt Field (default: message)'}</label>
                  <input
                    className="input mono"
                    value={promptField}
                    onChange={(e) => setPromptField(e.target.value)}
                    placeholder="message"
                  />
                </div>
                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, padding: '10px 12px', borderRadius: 14, background: 'var(--bg-subtle)', cursor: 'pointer', fontSize: 12.5 }}>
                  <input type="checkbox" checked={sseMode} onChange={(e) => setSseMode(e.target.checked)} />
                  <span>{lang === 'zh' ? 'SSE 流式响应模式' : 'SSE Streaming Mode'}</span>
                </label>
              </div>
            )}

            {protocol === 'mcp_server' && (
              <div style={{ marginTop: 10 }}>
                <label className="field-label">{lang === 'zh' ? 'MCP 工具名 (tool_name)' : 'MCP Tool Name'}</label>
                <input
                  className="input mono"
                  value={toolName}
                  onChange={(e) => setToolName(e.target.value)}
                  placeholder="ask_agent"
                />
              </div>
            )}

            <div style={{ marginTop: 10 }}>
              <button
                type="button"
                className="btn-ghost"
                style={{ fontSize: 11.5, padding: '4px 10px' }}
                onClick={() => setShowAdvanced((v) => !v)}
              >
                {showAdvanced
                  ? lang === 'zh'
                    ? '收起高级参数 ▴'
                    : 'Hide Advanced ▴'
                  : lang === 'zh'
                    ? '+ 高级参数（SLA / 限流 / 超时 / Cancel / System Prompt）'
                    : '+ Advanced (SLA / QPS / Timeout / Cancel / System Prompt)'}
              </button>
              {showAdvanced && (
                <div style={{ marginTop: 10, padding: '12px 14px', borderRadius: 12, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)', display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
                    <div>
                      <label className="field-label">SLA P95 (ms)</label>
                      <input className="input mono" style={{ background: 'var(--bg-card)' }} type="number" value={slaP95Ms} onChange={(e) => setSlaP95Ms(e.target.value)} />
                    </div>
                    <div>
                      <label className="field-label">{lang === 'zh' ? '限流 QPS（空=不限）' : 'QPS Limit'}</label>
                      <input className="input mono" style={{ background: 'var(--bg-card)' }} type="number" step="0.5" value={qpsLimit} onChange={(e) => setQpsLimit(e.target.value)} placeholder="e.g. 5" />
                    </div>
                    <div>
                      <label className="field-label">{lang === 'zh' ? '单次超时 (s)' : 'Timeout (s)'}</label>
                      <input className="input mono" style={{ background: 'var(--bg-card)' }} type="number" value={timeoutS} onChange={(e) => setTimeoutS(e.target.value)} />
                    </div>
                  </div>
                  {protocol === 'http_generic' && (
                    <div className="grid-2" style={{ gap: 8 }}>
                      <div>
                        <label className="field-label">{lang === 'zh' ? '回答提取字段 (answer_field)' : 'Answer Field'}</label>
                        <input className="input mono" style={{ background: 'var(--bg-card)' }} value={answerField} onChange={(e) => setAnswerField(e.target.value)} placeholder="data.answer / reply" />
                      </div>
                      <div>
                        <label className="field-label">{lang === 'zh' ? '主动取消接口 (cancel_endpoint)' : 'Cancel Endpoint'}</label>
                        <input className="input mono" style={{ background: 'var(--bg-card)' }} value={cancelEndpoint} onChange={(e) => setCancelEndpoint(e.target.value)} placeholder="https://.../cancel" />
                      </div>
                    </div>
                  )}
                  <div>
                    <label className="field-label">System Prompt ({lang === 'zh' ? '可选' : 'Optional'})</label>
                    <textarea className="input" style={{ background: 'var(--bg-card)' }} rows={2} value={systemPrompt} onChange={(e) => setSystemPrompt(e.target.value)} placeholder={lang === 'zh' ? '默认注入给 Agent 的系统指令...' : 'Optional default system prompt...'} />
                  </div>
                </div>
              )}
            </div>
          </div>

          <div style={{ padding: '14px 16px', borderRadius: 13, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)', display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span className="field-label" style={{ margin: 0 }}>
                4. {lang === 'zh' ? '鉴权配置（防止评测 401 拦截）' : 'Authentication'}
              </span>
              <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                {lang === 'zh' ? 'PostgreSQL 脱敏存储' : 'Masked in PG'}
              </span>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              {authCards.map((c) => (
                <button key={c.k} type="button" className={`option-pill-card ${authType === c.k ? 'is-active' : ''}`} onClick={() => setAuthType(c.k)}>
                  <div style={{ fontSize: 12.5, fontWeight: 650 }}>{c.title}</div>
                  <div className="mono" style={{ fontSize: 10.5, color: 'var(--ink-muted)', marginTop: 2 }}>
                    {c.sub}
                  </div>
                </button>
              ))}
            </div>

            {authType === 'bearer' && (
              <div>
                <label className="field-label">Bearer Token / API Key</label>
                <input
                  type="password"
                  className="input mono"
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  placeholder={authConfigured ? `已配置 (${authMasked})，留空保持不变` : '粘贴你的有效 API Key 或 Bearer Token'}
                />
              </div>
            )}

            {authType === 'custom_header' && (
              <div className="grid-2" style={{ gap: 10 }}>
                <div>
                  <label className="field-label">Header 名称</label>
                  <input className="input mono" value={authHeader} onChange={(e) => setAuthHeader(e.target.value)} placeholder="X-API-Key" />
                </div>
                <div>
                  <label className="field-label">Token / 密钥值</label>
                  <input
                    type="password"
                    className="input mono"
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder={authConfigured ? `已配置 (${authMasked})，留空不变` : '密钥值'}
                  />
                </div>
              </div>
            )}

            {authType === 'login_exchange' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div>
                  <label className="field-label">{lang === 'zh' ? '登录换签接口 URL (POST JSON)' : 'Login Endpoint URL'}</label>
                  <input className="input mono" value={loginUrl} onChange={(e) => setLoginUrl(e.target.value)} placeholder="http://localhost:8000/v1/auth/login" />
                </div>
                <div className="grid-2" style={{ gap: 10 }}>
                  <div>
                    <label className="field-label">{lang === 'zh' ? '用户名 (username)' : 'Username'}</label>
                    <input className="input" value={loginUsername} onChange={(e) => setLoginUsername(e.target.value)} placeholder="admin" />
                  </div>
                  <div>
                    <label className="field-label">{lang === 'zh' ? '密码 (password)' : 'Password'}</label>
                    <input
                      type="password"
                      className="input"
                      value={loginPassword}
                      onChange={(e) => setLoginPassword(e.target.value)}
                      placeholder={authConfigured ? '已保存，留空保持不变' : '输入密码'}
                    />
                  </div>
                </div>
              </div>
            )}
          </div>

          <div>
            <label className="field-label">5. {lang === 'zh' ? '绑定测试内容（该 Agent 专属评测集）' : 'Bound Evaluation Suites'}</label>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
              {datasets.map((ds) => {
                const picked = datasetIds.includes(ds.id);
                return (
                  <div key={ds.id} className={`suite-pick-card ${picked ? 'is-picked' : ''}`} onClick={() => toggleDataset(ds.id)}>
                    <div className="custom-check">{picked && <CheckSvg />}</div>
                    <div style={{ flex: 1, minWidth: 0, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span style={{ fontSize: 12.5, fontWeight: 550, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {ds.name}
                      </span>
                      <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)', flexShrink: 0 }}>
                        {ds.case_count} {lang === 'zh' ? '题' : 'c'}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        <div style={{ padding: '14px 22px', borderTop: '1px solid var(--border-soft)', background: 'var(--bg-subtle)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap', flexShrink: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            {agentId && (
              <button type="button" className="btn-ghost" style={{ color: 'var(--rose)', borderColor: 'var(--rose-soft)' }} onClick={handleDelete}>
                {lang === 'zh' ? '删除' : 'Delete'}
              </button>
            )}
            <button type="button" className="btn-ghost" disabled={saving} onClick={handleSaveAndVerify}>
              {lang === 'zh' ? '保存并检测连通' : 'Save & Verify Auth'}
            </button>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button type="button" className="btn-ghost" onClick={onClose}>
              {lang === 'zh' ? '取消' : 'Cancel'}
            </button>
            <button type="button" className="btn-primary" disabled={saving} onClick={() => persist(false)}>
              {lang === 'zh' ? '保存配置' : 'Save Agent'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
