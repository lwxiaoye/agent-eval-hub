import { useCallback, useEffect, useState } from 'react';
import { evalApi } from '../api';
import { PROTO_LABELS, tr } from '../i18n';
import type { AgentItem, DatasetInfo, EvalScheduleInfo, LangMode, ToastKind } from '../types';

interface AgentsViewProps {
  lang: LangMode;
  agents: AgentItem[];
  datasets: DatasetInfo[];
  onOpenNew: () => void;
  onEditAgent: (a: AgentItem) => void;
  onTestConn: (a: AgentItem) => void;
  onEvaluateAgent: (id: string) => void;
  onRefreshAll: () => Promise<void>;
  onToast: (msg: string, kind?: ToastKind) => void;
}

export function AgentsView({
  lang,
  agents,
  datasets,
  onOpenNew,
  onEditAgent,
  onTestConn,
  onEvaluateAgent,
  onRefreshAll,
  onToast,
}: AgentsViewProps) {
  const [schedules, setSchedules] = useState<EvalScheduleInfo[]>([]);
  const [showSchedForm, setShowSchedForm] = useState(false);
  const [sName, setSName] = useState('');
  const [sAgentId, setSAgentId] = useState(agents[0]?.id || '');
  const [sDatasetId, setSDatasetId] = useState(datasets[0]?.id || 'sys-rag-core');
  const [sInterval, setSInterval] = useState('60');
  const [sWebhook, setSWebhook] = useState('');
  const [triggeringId, setTriggeringId] = useState<string | null>(null);

  const loadSchedules = useCallback(async () => {
    try {
      const res = await evalApi.listSchedules();
      setSchedules(res.items);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    void loadSchedules();
  }, [loadSchedules]);

  useEffect(() => {
    if (agents.length > 0 && !agents.some((a) => a.id === sAgentId)) {
      setSAgentId(agents[0].id);
    }
  }, [agents, sAgentId]);

  useEffect(() => {
    if (datasets.length > 0 && !datasets.some((d) => d.id === sDatasetId)) {
      setSDatasetId(datasets[0].id);
    }
  }, [datasets, sDatasetId]);

  const handleCreateSchedule = async () => {
    if (!sName.trim() || !sAgentId) {
      onToast(lang === 'zh' ? '请填写任务名称并选择 Agent' : 'Name and Agent required', 'error');
      return;
    }
    try {
      await evalApi.createSchedule({
        name: sName.trim(),
        agent_id: sAgentId,
        dataset_ids: [sDatasetId],
        interval_minutes: Math.max(1, Number(sInterval) || 60),
        webhook_url: sWebhook.trim(),
        alert_on_fail_only: true,
      });
      setSName('');
      setSWebhook('');
      setShowSchedForm(false);
      await loadSchedules();
      onToast(lang === 'zh' ? '定时回归任务已创建' : 'Schedule created', 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleTriggerSchedule = async (id: string) => {
    setTriggeringId(id);
    try {
      const run = await evalApi.triggerSchedule(id);
      await loadSchedules();
      await onRefreshAll();
      onToast(
        lang === 'zh'
          ? `定时回归立即执行完成 · 通过率 ${run.summary.pass_rate}%`
          : `Schedule triggered · Pass Rate ${run.summary.pass_rate}%`,
        run.summary.hard_gates_all_pass ? 'success' : 'error',
      );
    } catch (e) {
      onToast((e as Error).message, 'error');
    } finally {
      setTriggeringId(null);
    }
  };

  const handleDeleteSchedule = async (id: string) => {
    try {
      await evalApi.deleteSchedule(id);
      await loadSchedules();
      onToast(lang === 'zh' ? '已删除定时任务' : 'Schedule deleted', 'info');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };
  const renderAuthBadge = (a: AgentItem) => {
    if (a.protocol === 'demo_mock') {
      return <span className="chip chip-indigo">{lang === 'zh' ? '本地模拟' : 'Local Demo'}</span>;
    }
    if (a.auth_configured) {
      const labelMap: Record<string, string> = {
        bearer: lang === 'zh' ? '已配 Bearer 鉴权' : 'Bearer Auth',
        custom_header: lang === 'zh' ? '已配请求头鉴权' : 'Header Auth',
        login_exchange: lang === 'zh' ? '已配登录换签' : 'Login Auth',
      };
      return (
        <span className="chip chip-jade">
          <span className="dot" style={{ background: 'var(--jade)' }} />
          {labelMap[a.auth_type] || 'Auth OK'}
          {a.auth_masked ? ` · ${a.auth_masked}` : ''}
        </span>
      );
    }
    return (
      <button
        type="button"
        className="chip chip-rose"
        style={{ cursor: 'pointer' }}
        onClick={() => onEditAgent(a)}
        title={lang === 'zh' ? '点击补填鉴权凭据，避免评测被 401 拦截' : 'Configure auth'}
      >
        <span className="dot" style={{ background: 'var(--rose)' }} />
        {lang === 'zh' ? '未配置鉴权 · 去配置' : 'No Auth · Setup'}
      </button>
    );
  };

  return (
    <>
      <div className="card anim-in" style={{ padding: '22px 26px', marginBottom: 18, display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700, letterSpacing: '-0.025em', color: 'var(--ink-primary)' }}>
            {tr(lang, 'targetsTitle')}
          </h2>
          <div style={{ fontSize: 13, color: 'var(--ink-secondary)', marginTop: 4 }}>{tr(lang, 'targetsSub')}</div>
        </div>
        <button type="button" className="btn-primary" style={{ padding: '9px 16px' }} onClick={onOpenNew}>
          <span>+</span>
          <span>{tr(lang, 'connectNewAgent')}</span>
        </button>
      </div>

      <div className="grid-2" style={{ gap: 18 }}>
        {agents.map((a, idx) => {
          const bound = a.bound_datasets || [];
          const totalCases = bound.reduce((s, d) => s + (d.case_count || 0), 0);
          const latestRate = a.latest_run?.summary ? Number(a.latest_run.summary.pass_rate) : null;
          const desc =
            (a.description || '').trim() ||
            (lang === 'zh'
              ? '暂未填写简介，点击右下角「配置 / 鉴权」补充该 Agent 的业务定位与鉴权方式。'
              : 'No summary yet. Click Configure to add description and authentication.');

          return (
            <article key={a.id} className={`card anim-in d${(idx % 4) + 1}`} style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: 18 }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0 }}>
                    <div className="agent-avatar mono" style={{ width: 40, height: 40, borderRadius: 11, fontSize: 13, fontWeight: 700, background: 'var(--bg-subtle)' }}>
                      {a.avatar}
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <h3 style={{ margin: 0, fontSize: 18, fontWeight: 700, letterSpacing: '-0.025em', lineHeight: 1.25, color: 'var(--ink-primary)' }}>
                        {a.name}
                      </h3>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 7, marginTop: 5, flexWrap: 'wrap' }}>
                        {renderAuthBadge(a)}
                        <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                          {PROTO_LABELS[a.protocol][lang]}
                        </span>
                      </div>
                    </div>
                  </div>
                  {latestRate !== null && (
                    <div style={{ textAlign: 'right', flexShrink: 0 }}>
                      <div
                        className="mono"
                        style={{
                          fontSize: 19,
                          fontWeight: 700,
                          letterSpacing: '-0.03em',
                          lineHeight: 1,
                          color: latestRate >= 90 ? 'var(--jade)' : latestRate >= 60 ? 'var(--slate-indigo)' : 'var(--rose)',
                        }}
                      >
                        {latestRate.toFixed(0)}%
                      </div>
                      <div style={{ fontSize: 10.5, color: 'var(--ink-muted)', marginTop: 3 }}>
                        {lang === 'zh' ? '最近通过率' : 'Pass Rate'}
                      </div>
                    </div>
                  )}
                </div>

                <p style={{ margin: '14px 0 0', fontSize: 13.5, lineHeight: 1.65, color: 'var(--ink-secondary)' }}>{desc}</p>

                <div style={{ marginTop: 16, padding: '13px 15px', borderRadius: 12, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 9 }}>
                    <span style={{ fontSize: 11, fontWeight: 650, letterSpacing: '0.06em', textTransform: 'uppercase', color: 'var(--ink-muted)' }}>
                      {lang === 'zh' ? '测试内容' : 'EVALUATION SCOPE'}
                    </span>
                    <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                      {bound.length} {lang === 'zh' ? '套评测集' : 'suites'} · {totalCases} {lang === 'zh' ? '题' : 'cases'}
                    </span>
                  </div>
                  {bound.length ? (
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7 }}>
                      {bound.map((d) => (
                        <span key={d.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '4px 10px', borderRadius: 8, background: 'var(--bg-card)', border: '1px solid var(--border-soft)', fontSize: 12, fontWeight: 500, color: 'var(--ink-primary)' }}>
                          <span className="dot" style={{ background: d.origin === 'system' ? 'var(--slate-indigo)' : 'var(--jade)' }} />
                          <span>{d.name}</span>
                          <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                            {d.case_count}
                          </span>
                        </span>
                      ))}
                    </div>
                  ) : (
                    <div style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                      {lang === 'zh' ? '尚未绑定测试内容，点击下方配置勾选评测集。' : 'No suites bound yet.'}
                    </div>
                  )}
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, paddingTop: 12, borderTop: '1px solid var(--border-soft)' }}>
                <button type="button" className="btn-ghost" style={{ fontSize: 12, padding: '6px 12px' }} onClick={() => onEditAgent(a)}>
                  {lang === 'zh' ? '配置 / 鉴权' : 'Configure & Auth'}
                </button>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <button type="button" className="btn-ghost" style={{ fontSize: 12, padding: '6px 11px' }} onClick={() => onTestConn(a)}>
                    {lang === 'zh' ? '检测连通' : 'Verify'}
                  </button>
                  <button type="button" className="btn-primary" style={{ fontSize: 12, padding: '6px 13px' }} onClick={() => onEvaluateAgent(a.id)}>
                    {lang === 'zh' ? '去评测 →' : 'Evaluate →'}
                  </button>
                </div>
              </div>
            </article>
          );
        })}
      </div>

      {/* Scheduled Regression & Webhook Alerts */}
      <div className="card anim-in" style={{ padding: '20px 24px', marginTop: 22 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', marginBottom: 14 }}>
          <div>
            <h3 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>
              {lang === 'zh' ? '定时回归与 Webhook 告警' : 'Scheduled Regressions & Webhook Alerts'}
            </h3>
            <div style={{ fontSize: 12.5, color: 'var(--ink-muted)', marginTop: 3 }}>
              {lang === 'zh'
                ? '按固定周期自动重跑核心评测集，硬门禁失败时自动推送告警至飞书 / 钉钉 / Slack Webhook。'
                : 'Run regression suites on a schedule and notify Feishu / DingTalk / Slack webhooks on failure.'}
            </div>
          </div>
          <button type="button" className="btn-primary" style={{ fontSize: 12, padding: '7px 13px' }} onClick={() => setShowSchedForm((v) => !v)}>
            {showSchedForm ? (lang === 'zh' ? '收起表单' : 'Close') : lang === 'zh' ? '+ 新建定时回归' : '+ New Schedule'}
          </button>
        </div>

        {showSchedForm && (
          <div style={{ padding: '16px 18px', borderRadius: 12, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)', marginBottom: 16 }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 10, marginBottom: 10 }}>
              <div>
                <label className="field-label">{lang === 'zh' ? '任务名称' : 'Schedule Name'}</label>
                <input className="input" style={{ background: 'var(--bg-card)' }} value={sName} onChange={(e) => setSName(e.target.value)} placeholder="如：每小时 RAG 核心巡检" />
              </div>
              <div>
                <label className="field-label">{lang === 'zh' ? '目标 Agent' : 'Target Agent'}</label>
                <select className="input" style={{ background: 'var(--bg-card)' }} value={sAgentId} onChange={(e) => setSAgentId(e.target.value)}>
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.short_name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="field-label">{lang === 'zh' ? '评测集' : 'Dataset'}</label>
                <select className="input" style={{ background: 'var(--bg-card)' }} value={sDatasetId} onChange={(e) => setSDatasetId(e.target.value)}>
                  {datasets.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="field-label">{lang === 'zh' ? '周期（分钟）' : 'Interval (min)'}</label>
                <input className="input mono" style={{ background: 'var(--bg-card)' }} type="number" min="1" value={sInterval} onChange={(e) => setSInterval(e.target.value)} />
              </div>
            </div>
            <div style={{ display: 'flex', gap: 10, alignItems: 'flex-end', flexWrap: 'wrap' }}>
              <div style={{ flex: 1, minWidth: 240 }}>
                <label className="field-label">{lang === 'zh' ? '告警 Webhook URL（可选）' : 'Webhook URL (Optional)'}</label>
                <input className="input" style={{ background: 'var(--bg-card)' }} value={sWebhook} onChange={(e) => setSWebhook(e.target.value)} placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..." />
              </div>
              <button type="button" className="btn-primary" style={{ padding: '8px 16px' }} onClick={() => void handleCreateSchedule()}>
                {lang === 'zh' ? '保存定时任务' : 'Save Schedule'}
              </button>
            </div>
          </div>
        )}

        {schedules.length === 0 ? (
          <div style={{ fontSize: 12.5, color: 'var(--ink-muted)', padding: '12px 0' }}>
            {lang === 'zh' ? '暂无定时回归任务，点击右上角「+ 新建定时回归」创建。' : 'No scheduled regressions yet.'}
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {schedules.map((sc) => (
              <div
                key={sc.id}
                style={{
                  padding: '12px 16px',
                  borderRadius: 12,
                  background: 'var(--bg-subtle)',
                  border: '1px solid var(--border-soft)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 12,
                  flexWrap: 'wrap',
                }}
              >
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <strong style={{ fontSize: 14 }}>{sc.name}</strong>
                    <span className="chip mono">每 {sc.interval_minutes} 分钟</span>
                    <span className="chip chip-indigo mono">{sc.agent_id}</span>
                    {sc.last_status && (
                      <span className={`chip ${sc.last_status === 'pass' ? 'chip-jade' : 'chip-rose'}`}>
                        {sc.last_status === 'pass' ? (lang === 'zh' ? '上次通过' : 'Last PASS') : lang === 'zh' ? '上次告警' : 'Last FAIL'}
                      </span>
                    )}
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--ink-muted)', marginTop: 4 }}>
                    {lang === 'zh' ? '评测集：' : 'Suites: '}
                    {sc.dataset_ids.join(', ')}
                    {sc.webhook_url ? ' · Webhook 已配置' : ''}
                  </div>
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    className="btn-primary"
                    style={{ padding: '5px 11px', fontSize: 12 }}
                    disabled={triggeringId === sc.id}
                    onClick={() => void handleTriggerSchedule(sc.id)}
                  >
                    {triggeringId === sc.id ? (lang === 'zh' ? '执行中...' : 'Running...') : lang === 'zh' ? '立即执行' : 'Run Now'}
                  </button>
                  <button
                    type="button"
                    className="btn-ghost"
                    style={{ padding: '5px 9px', fontSize: 12, color: 'var(--rose)' }}
                    onClick={() => void handleDeleteSchedule(sc.id)}
                  >
                    {lang === 'zh' ? '删除' : 'Del'}
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
