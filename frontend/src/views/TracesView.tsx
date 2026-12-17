import { useCallback, useEffect, useState } from 'react';
import { evalApi } from '../api';
import { tr } from '../i18n';
import type {
  DiagnoseResponse,
  EvalResultRecord,
  EvalRunInfo,
  IngestedTraceInfo,
  JudgeTemplateInfo,
  LangMode,
  OnlineEvalRuleInfo,
  OtlpAnalyticsResponse,
  OtlpThreadInfo,
  ToastKind,
} from '../types';

interface TracesViewProps {
  lang: LangMode;
  run: EvalRunInfo | null;
  diagnosis: DiagnoseResponse | null;
  judges: JudgeTemplateInfo[];
  onRunDiagnose: () => void;
  onSaveSuggestedPrompt?: (promptName: string, systemPrompt: string) => Promise<void>;
  onInspectTrace: (r: EvalResultRecord) => void;
  onToast: (msg: string, kind?: ToastKind) => void;
}

export function TracesView({ lang, run, diagnosis, judges, onRunDiagnose, onSaveSuggestedPrompt, onInspectTrace, onToast }: TracesViewProps) {
  const [tab, setTab] = useState<'eval' | 'otlp' | 'rules'>('eval');
  const [otlpTraces, setOtlpTraces] = useState<IngestedTraceInfo[]>([]);
  const [otlpThreads, setOtlpThreads] = useState<OtlpThreadInfo[]>([]);
  const [otlpAnalytics, setOtlpAnalytics] = useState<OtlpAnalyticsResponse | null>(null);
  const [otlpMode, setOtlpMode] = useState<'traces' | 'threads'>('traces');
  const [otlpQuery, setOtlpQuery] = useState('');
  const [loadingOtlp, setLoadingOtlp] = useState(false);

  const [rules, setRules] = useState<OnlineEvalRuleInfo[]>([]);
  const [showRuleForm, setShowRuleForm] = useState(false);
  const [rName, setRName] = useState('');
  const [rService, setRService] = useState('*');
  const [rSample, setRSample] = useState('1.0');
  const [rJudgeId, setRJudgeId] = useState(judges[0]?.id || 'judge-faithfulness');
  const [rWebhook, setRWebhook] = useState('');

  useEffect(() => {
    if (judges.length > 0 && !judges.some((j) => j.id === rJudgeId)) {
      setRJudgeId(judges[0].id);
    }
  }, [judges, rJudgeId]);

  const loadRules = useCallback(async () => {
    try {
      const res = await evalApi.listOnlineRules();
      setRules(res.items);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    if (tab === 'otlp') {
      setLoadingOtlp(true);
      Promise.all([
        evalApi.listIngestedTraces(50),
        evalApi.listOtlpThreads(50),
        evalApi.getOtlpAnalytics(7).catch(() => null),
      ])
        .then(([trRes, thRes, anRes]) => {
          setOtlpTraces(trRes.items);
          setOtlpThreads(thRes.items);
          setOtlpAnalytics(anRes);
        })
        .catch(() => {
          setOtlpTraces([]);
          setOtlpThreads([]);
          setOtlpAnalytics(null);
        })
        .finally(() => setLoadingOtlp(false));
    } else if (tab === 'rules') {
      void loadRules();
    }
  }, [tab, loadRules]);

  const handleCreateRule = async () => {
    if (!rName.trim()) {
      onToast(lang === 'zh' ? '请填写规则名称' : 'Rule name required', 'error');
      return;
    }
    try {
      await evalApi.createOnlineRule({
        name: rName.trim(),
        service_name: rService.trim() || '*',
        sample_rate: Math.min(1, Math.max(0.05, Number(rSample) || 1.0)),
        judge_template_id: rJudgeId || judges[0]?.id || 'judge-faithfulness',
        auto_enqueue_on_fail: true,
        webhook_url: rWebhook.trim(),
        enabled: true,
      });
      setRName('');
      setRWebhook('');
      setShowRuleForm(false);
      await loadRules();
      onToast(lang === 'zh' ? '线上自动评测规则已生效' : 'Online eval rule created', 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleToggleRule = async (rl: OnlineEvalRuleInfo) => {
    try {
      await evalApi.updateOnlineRule(rl.id, { enabled: !rl.enabled });
      await loadRules();
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleDeleteRule = async (id: string) => {
    try {
      await evalApi.deleteOnlineRule(id);
      await loadRules();
      onToast(lang === 'zh' ? '已删除规则' : 'Rule deleted', 'info');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const results = run?.results || [];
  const fails = results.filter((r) => !r.passed);
  const passText = lang === 'zh' ? '通过' : 'PASS';
  const failText = lang === 'zh' ? '未通过' : 'FAIL';

  return (
    <>
      <div className="card anim-in" style={{ padding: '20px 24px', marginBottom: 16, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>{tr(lang, 'tracesTitle')}</h2>
          <div style={{ fontSize: 12.5, color: 'var(--ink-muted)', marginTop: 3 }}>
            {tab === 'eval'
              ? tr(lang, 'tracesSub')
              : tab === 'otlp'
                ? lang === 'zh'
                  ? '标准 OpenTelemetry OTLP/HTTP JSON 接收端点：POST /api/otel/v1/traces'
                  : 'Standard OTLP/HTTP JSON endpoint: POST /api/otel/v1/traces'
                : lang === 'zh'
                  ? '生产 Trace 流入后自动按采样率运行 AI 裁判，未通过样本自动推入「人工复核台」并触发 Webhook 告警。'
                  : 'Automatically score incoming OTLP traces with AI Judges and enqueue low-scoring traces for human review.'}
          </div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <div className="seg">
            <button type="button" className={`seg-btn ${tab === 'eval' ? 'is-active' : ''}`} onClick={() => setTab('eval')}>
              {lang === 'zh' ? '评测链路' : 'Eval Traces'} ({results.length})
            </button>
            <button type="button" className={`seg-btn ${tab === 'otlp' ? 'is-active' : ''}`} onClick={() => setTab('otlp')}>
              {lang === 'zh' ? 'OTLP 实时上报' : 'OTLP Ingested'}
            </button>
            <button type="button" className={`seg-btn ${tab === 'rules' ? 'is-active' : ''}`} onClick={() => setTab('rules')}>
              {lang === 'zh' ? '线上评测规则' : 'Online Rules'} ({rules.length})
            </button>
          </div>
          {tab === 'eval' && run && (
            <>
              <a href={evalApi.getReportUrl(run.id, 'markdown')} download className="btn-ghost" style={{ textDecoration: 'none', fontSize: 12 }}>
                {lang === 'zh' ? '导出 Markdown' : 'Export MD'}
              </a>
              <a href={evalApi.getReportUrl(run.id, 'csv')} download className="btn-ghost" style={{ textDecoration: 'none', fontSize: 12 }}>
                {lang === 'zh' ? '导出 CSV' : 'Export CSV'}
              </a>
              <button type="button" className="btn-ghost" onClick={onRunDiagnose}>
                Eval Agent {lang === 'zh' ? '一键归因' : 'Diagnose'}
              </button>
              <span className={`chip ${fails.length ? 'chip-rose' : 'chip-jade'}`}>
                {fails.length} {lang === 'zh' ? '条未通过' : 'fails'}
              </span>
            </>
          )}
          {tab === 'rules' && (
            <button type="button" className="btn-primary" style={{ fontSize: 12, padding: '6px 12px' }} onClick={() => setShowRuleForm((v) => !v)}>
              {showRuleForm ? (lang === 'zh' ? '收起' : 'Close') : lang === 'zh' ? '+ 新建线上规则' : '+ New Rule'}
            </button>
          )}
        </div>
      </div>

      {tab === 'eval' && (
        <>
          {!run ? (
            <div className="card anim-in" style={{ padding: 40, textAlign: 'center', color: 'var(--ink-muted)' }}>
              {lang === 'zh' ? '暂无链路诊断记录，请先发起评测。' : 'No traces yet.'}
            </div>
          ) : (
            <>
              {diagnosis && (
                <div className="card anim-in" style={{ padding: '16px 20px', marginBottom: 14, borderColor: 'var(--slate-indigo)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 8, flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <strong style={{ fontSize: 13.5, color: 'var(--slate-indigo)' }}>
                        {lang === 'zh' ? 'Eval Agent 智能归因报告' : 'Eval Agent Diagnosis'} · {diagnosis.run_id}
                      </strong>
                      <span className={`chip ${diagnosis.mode === 'llm_agent' ? 'chip-jade' : ''}`} style={{ fontSize: 11 }}>
                        {diagnosis.mode === 'llm_agent'
                          ? `${diagnosis.model || 'LLM'} ${lang === 'zh' ? '深度归因' : 'LLM Analysis'}`
                          : lang === 'zh'
                            ? '规则归因'
                            : 'Rule-based'}
                      </span>
                    </div>
                  </div>
                  {diagnosis.root_cause_summary && (
                    <div style={{ fontSize: 13, color: 'var(--ink-primary)', fontWeight: 500, marginBottom: 8 }}>
                      {diagnosis.root_cause_summary}
                    </div>
                  )}
                  <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12.5, color: 'var(--ink-secondary)' }}>
                    {diagnosis.recommendations.map((rec, i) => (
                      <li key={i} style={{ margin: '3px 0' }}>
                        {rec}
                      </li>
                    ))}
                  </ul>
                  {diagnosis.suggested_system_prompt && (
                    <div style={{ marginTop: 12, padding: '10px 12px', borderRadius: 10, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)' }}>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 6, flexWrap: 'wrap' }}>
                        <span style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-primary)' }}>
                          {lang === 'zh' ? 'AI 建议的新版 System Prompt' : 'Suggested System Prompt'}
                        </span>
                        {onSaveSuggestedPrompt && (
                          <button
                            type="button"
                            className="btn-primary"
                            style={{ padding: '4px 12px', fontSize: 11.5 }}
                            onClick={() => void onSaveSuggestedPrompt(`${diagnosis.agent_id}-autofix`, diagnosis.suggested_system_prompt!)}
                          >
                            ↗ {lang === 'zh' ? '存入 Prompt 版本库并去调试' : 'Save & Open Playground'}
                          </button>
                        )}
                      </div>
                      <pre className="mono" style={{ margin: 0, fontSize: 11.5, whiteSpace: 'pre-wrap', color: 'var(--ink-secondary)', maxHeight: 130, overflowY: 'auto' }}>
                        {diagnosis.suggested_system_prompt}
                      </pre>
                    </div>
                  )}
                </div>
              )}

              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {results.map((r, idx) => {
                  const spans = r.spans || [];
                  const totalMs = spans.reduce((sum, x) => sum + Number(x.duration_ms || 0), 0) || 1;
                  return (
                    <div key={r.id} className={`card anim-in d${(idx % 4) + 1}`} style={{ padding: '18px 20px', cursor: 'pointer' }} onClick={() => onInspectTrace(r)}>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                          <span className={`chip ${r.passed ? 'chip-jade' : 'chip-rose'}`}>{r.passed ? passText : failText}</span>
                          <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                            {r.case_id}
                          </span>
                          <strong style={{ fontSize: 14 }}>{r.case_title}</strong>
                        </div>
                        <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                          {(Number(r.latency_ms) / 1000).toFixed(2)}s · {r.steps} {lang === 'zh' ? '步' : 'steps'} · {r.total_tokens} tok
                          {r.estimated_cost_usd != null ? ` · $${Number(r.estimated_cost_usd).toFixed(4)}` : ''}
                        </span>
                      </div>
                      <div style={{ fontSize: 12.5, color: 'var(--ink-secondary)', margin: '8px 0 12px' }}>{r.diagnosis}</div>
                      <div style={{ display: 'flex', gap: 3, height: 7, borderRadius: 999, overflow: 'hidden', background: 'var(--bg-subtle)' }}>
                        {spans.map((sp) => {
                          const col = sp.kind === 'err' ? 'var(--rose)' : sp.kind === 'llm' ? 'var(--slate-indigo)' : sp.kind === 'tool' ? 'var(--iris)' : 'var(--mineral-teal)';
                          return <div key={sp.span_id} title={`${sp.name} (${sp.duration_ms}ms)`} style={{ width: `${((Number(sp.duration_ms) / totalMs) * 100).toFixed(1)}%`, background: col, borderRadius: 999 }} />;
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </>
      )}

      {tab === 'otlp' && (
        <>
          {otlpAnalytics && (
            <div className="card anim-in" style={{ padding: '16px 20px', marginBottom: 14 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
                <div style={{ fontSize: 13.5, fontWeight: 650, color: 'var(--ink-primary)' }}>
                  {lang === 'zh' ? `生产流量监控看板（近 ${otlpAnalytics.days} 天）` : `Production Analytics (${otlpAnalytics.days}d)`}
                </div>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                  {lang === 'zh' ? '线上裁决样本' : 'Online Evals'}: {otlpAnalytics.online_eval_count} · Cost: ${otlpAnalytics.total_cost_usd.toFixed(4)}
                </span>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10, marginBottom: otlpAnalytics.daily_series.length > 0 ? 14 : 0 }}>
                <div style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-subtle)' }}>
                  <div style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>{lang === 'zh' ? '总 Trace 数' : 'Total Traces'}</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 700, marginTop: 3 }}>{otlpAnalytics.total_traces}</div>
                </div>
                <div style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-subtle)' }}>
                  <div style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>{lang === 'zh' ? '异常错误率' : 'Error Rate'}</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 700, marginTop: 3, color: otlpAnalytics.error_rate > 5 ? 'var(--rose)' : 'var(--jade)' }}>
                    {otlpAnalytics.error_rate.toFixed(1)}%
                  </div>
                </div>
                <div style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-subtle)' }}>
                  <div style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>{lang === 'zh' ? '平均延迟' : 'Avg Latency'}</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 700, marginTop: 3 }}>
                    {(otlpAnalytics.avg_latency_ms / 1000).toFixed(2)}s
                  </div>
                </div>
                <div style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-subtle)' }}>
                  <div style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>{lang === 'zh' ? '线上裁决通过率' : 'Online Eval Pass'}</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 700, marginTop: 3, color: 'var(--slate-indigo)' }}>
                    {otlpAnalytics.online_pass_rate == null ? '—' : `${otlpAnalytics.online_pass_rate.toFixed(1)}%`}
                  </div>
                </div>
              </div>
              {otlpAnalytics.daily_series.length > 0 && (() => {
                const maxTraces = Math.max(1, ...otlpAnalytics.daily_series.map((d) => d.traces));
                return (
                  <div style={{ display: 'flex', alignItems: 'flex-end', gap: 10, height: 74, paddingTop: 6, borderTop: '1px solid var(--border-soft)' }}>
                    {otlpAnalytics.daily_series.map((d) => {
                      const hPct = Math.max(8, Math.round((d.traces / maxTraces) * 46));
                      const errPct = d.errors > 0 ? Math.max(4, Math.round((d.errors / maxTraces) * 46)) : 0;
                      return (
                        <div key={d.date} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4 }} title={`${d.date}: ${d.traces} traces, ${d.errors} errors, $${d.cost_usd.toFixed(4)}`}>
                          <div style={{ width: '100%', maxWidth: 34, height: 48, display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', alignItems: 'center' }}>
                            <div style={{ width: '100%', height: hPct, borderRadius: 6, background: 'var(--slate-indigo)', position: 'relative', overflow: 'hidden' }}>
                              {errPct > 0 && (
                                <div style={{ position: 'absolute', bottom: 0, left: 0, right: 0, height: errPct, background: 'var(--rose)' }} />
                              )}
                            </div>
                          </div>
                          <span className="mono" style={{ fontSize: 10, color: 'var(--ink-muted)' }}>{d.date.length >= 10 ? d.date.slice(5) : d.date}</span>
                        </div>
                      );
                    })}
                  </div>
                );
              })()}
            </div>
          )}

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 12, flexWrap: 'wrap' }}>
            <input
              className="input"
              style={{ maxWidth: 320, background: 'var(--bg-card)', fontSize: 12.5 }}
              placeholder={lang === 'zh' ? '按服务名、Session ID 或 Span 名搜索...' : 'Filter by service, session, or span...'}
              value={otlpQuery}
              onChange={(e) => setOtlpQuery(e.target.value)}
            />
            <div className="seg">
              <button type="button" className={`seg-btn ${otlpMode === 'traces' ? 'is-active' : ''}`} onClick={() => setOtlpMode('traces')}>
                {lang === 'zh' ? '按 Trace 列表' : 'Traces'} ({otlpTraces.length})
              </button>
              <button type="button" className={`seg-btn ${otlpMode === 'threads' ? 'is-active' : ''}`} onClick={() => setOtlpMode('threads')}>
                {lang === 'zh' ? '按会话聚合 (Threads)' : 'Threads'} ({otlpThreads.length})
              </button>
            </div>
          </div>

          {loadingOtlp ? (
            <div className="card" style={{ padding: 36, textAlign: 'center', color: 'var(--ink-muted)' }}>
              {lang === 'zh' ? '正在加载 OTLP 上报链路...' : 'Loading OTLP traces...'}
            </div>
          ) : otlpMode === 'threads' ? (
            otlpThreads.length === 0 ? (
              <div className="card" style={{ padding: 36, textAlign: 'center', color: 'var(--ink-muted)' }}>
                {lang === 'zh' ? '暂无聚合会话数据' : 'No OTLP threads yet'}
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {otlpThreads
                  .filter(
                    (th) =>
                      !otlpQuery.trim() ||
                      th.session_id.toLowerCase().includes(otlpQuery.toLowerCase()) ||
                      th.service_name.toLowerCase().includes(otlpQuery.toLowerCase()),
                  )
                  .map((th) => (
                    <div key={th.session_id} className="card" style={{ padding: '16px 20px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <span className="chip chip-indigo mono">{th.service_name}</span>
                          <strong className="mono" style={{ fontSize: 13.5 }}>{th.session_id}</strong>
                          <span className="chip mono">{th.trace_count} {lang === 'zh' ? '条 Trace' : 'traces'}</span>
                          {th.error_count > 0 && <span className="chip chip-rose">{th.error_count} {lang === 'zh' ? '异常' : 'errors'}</span>}
                        </div>
                        <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                          {(th.total_duration_ms / 1000).toFixed(2)}s · {th.total_tokens} tok · ${th.total_cost_usd.toFixed(4)}
                        </span>
                      </div>
                    </div>
                  ))}
              </div>
            )
          ) : otlpTraces.length === 0 ? (
            <div className="card" style={{ padding: 36, textAlign: 'center', color: 'var(--ink-muted)' }}>
              <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--ink-primary)', marginBottom: 6 }}>
                {lang === 'zh' ? '尚未收到外部 OTLP Trace 上报' : 'No OTLP traces ingested yet'}
              </div>
              <div className="mono" style={{ fontSize: 12 }}>
                POST /api/otel/v1/traces (OpenTelemetry OTLP/HTTP JSON)
              </div>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {otlpTraces
                .filter(
                  (t) =>
                    !otlpQuery.trim() ||
                    t.service_name.toLowerCase().includes(otlpQuery.toLowerCase()) ||
                    (t.session_id || '').toLowerCase().includes(otlpQuery.toLowerCase()) ||
                    (t.root_span_name || '').toLowerCase().includes(otlpQuery.toLowerCase()),
                )
                .map((t) => {
                const spans = t.spans || [];
                const totalMs = spans.reduce((s, x) => s + Number(x.duration_ms || 0), 0) || 1;
                return (
                  <div
                    key={t.trace_id}
                    className="card"
                    style={{ padding: '18px 20px', cursor: 'pointer' }}
                    onClick={() =>
                      onInspectTrace({
                        id: t.trace_id,
                        run_id: t.run_id || 'otlp',
                        dataset_id: t.service_name,
                        case_id: t.case_id || t.trace_id.slice(0, 10),
                        case_title: t.root_span_name || t.service_name,
                        dimension: t.session_id ? `session:${t.session_id}` : 'otlp',
                        passed: t.online_passed ?? t.status === 'ok',
                        hard_gate_passed: t.status === 'ok',
                        pass_at_k: 1,
                        pass_pow_k: 1,
                        latency_ms: t.total_duration_ms,
                        steps: spans.length,
                        total_tokens: t.total_tokens,
                        estimated_cost_usd: t.estimated_cost_usd,
                        diagnosis: `OTLP Service: ${t.service_name} · ${spans.length} nested spans${t.session_id ? ` · Session ${t.session_id}` : ''}`,
                        answer_preview: '',
                        scores: t.online_scores || [],
                        spans,
                      })
                    }
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', marginBottom: 8 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <span className={`chip ${t.status === 'ok' ? 'chip-jade' : 'chip-rose'}`}>{t.status.toUpperCase()}</span>
                        {t.online_passed != null && (
                          <span className={`chip ${t.online_passed ? 'chip-jade' : 'chip-rose'}`}>
                            {t.online_passed ? (lang === 'zh' ? '线上裁决通过' : 'Online PASS') : lang === 'zh' ? '线上告警 · 已入复核台' : 'Online FAIL · Queued'}
                          </span>
                        )}
                        <span className="chip chip-indigo mono">{t.service_name}</span>
                        {t.session_id && <span className="chip mono">session:{t.session_id}</span>}
                        <strong style={{ fontSize: 14 }}>{t.root_span_name || t.trace_id}</strong>
                      </div>
                      <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                        {(t.total_duration_ms / 1000).toFixed(2)}s · {spans.length} spans · {t.total_tokens} tok · ${t.estimated_cost_usd.toFixed(4)}
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: 3, height: 7, borderRadius: 999, overflow: 'hidden', background: 'var(--bg-subtle)' }}>
                      {spans.map((sp) => {
                        const col = sp.kind === 'err' ? 'var(--rose)' : sp.kind === 'llm' ? 'var(--slate-indigo)' : sp.kind === 'tool' ? 'var(--iris)' : 'var(--mineral-teal)';
                        return <div key={sp.span_id} title={`${sp.name} (${sp.duration_ms}ms)`} style={{ width: `${((Number(sp.duration_ms) / totalMs) * 100).toFixed(1)}%`, background: col, borderRadius: 999 }} />;
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}

      {tab === 'rules' && (
        <>
          {showRuleForm && (
            <div className="card anim-in" style={{ padding: '18px 22px', marginBottom: 16 }}>
              <h3 style={{ margin: '0 0 12px', fontSize: 15, fontWeight: 650 }}>
                {lang === 'zh' ? '新建线上自动评测规则（Trace → AI 裁判 → 人工复核）' : 'Create Online Eval Rule'}
              </h3>
              <div className="grid-2" style={{ gap: 12, marginBottom: 12 }}>
                <div>
                  <label className="field-label">{lang === 'zh' ? '规则名称' : 'Rule Name'}</label>
                  <input className="input" value={rName} onChange={(e) => setRName(e.target.value)} placeholder="如：生产 RAG 幻觉实时巡检" />
                </div>
                <div>
                  <label className="field-label">{lang === 'zh' ? '监听服务名（* 表示全部）' : 'Target Service Name (* for all)'}</label>
                  <input className="input mono" value={rService} onChange={(e) => setRService(e.target.value)} placeholder="*" />
                </div>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12, marginBottom: 12 }}>
                <div>
                  <label className="field-label">{lang === 'zh' ? '绑定 AI 裁判模板' : 'AI Judge Template'}</label>
                  <select className="input" value={rJudgeId} onChange={(e) => setRJudgeId(e.target.value)}>
                    {judges.map((j) => (
                      <option key={j.id} value={j.id}>
                        {j.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="field-label">{lang === 'zh' ? '采样率 (0.05 ~ 1.0)' : 'Sample Rate'}</label>
                  <input className="input mono" type="number" step="0.1" min="0.05" max="1" value={rSample} onChange={(e) => setRSample(e.target.value)} />
                </div>
                <div>
                  <label className="field-label">{lang === 'zh' ? '告警 Webhook（可选）' : 'Alert Webhook (Optional)'}</label>
                  <input className="input" value={rWebhook} onChange={(e) => setRWebhook(e.target.value)} placeholder="https://open.feishu.cn/..." />
                </div>
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button type="button" className="btn-ghost" onClick={() => setShowRuleForm(false)}>
                  {lang === 'zh' ? '取消' : 'Cancel'}
                </button>
                <button type="button" className="btn-primary" onClick={() => void handleCreateRule()}>
                  {lang === 'zh' ? '保存并启用' : 'Save Rule'}
                </button>
              </div>
            </div>
          )}

          {rules.length === 0 ? (
            <div className="card" style={{ padding: 36, textAlign: 'center', color: 'var(--ink-muted)' }}>
              {lang === 'zh' ? '暂未配置线上自动评测规则。点击右上角「+ 新建线上规则」开启生产流量自动质检。' : 'No online eval rules configured yet.'}
            </div>
          ) : (
            <div className="grid-2">
              {rules.map((rl) => (
                <div key={rl.id} className="card" style={{ padding: '18px 20px', display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                      <span className={`chip ${rl.enabled ? 'chip-jade' : ''}`}>{rl.enabled ? (lang === 'zh' ? '运行中' : 'Active') : lang === 'zh' ? '已暂停' : 'Paused'}</span>
                      <span className="chip mono">service: {rl.service_name}</span>
                      <span className="chip mono">{Math.round(rl.sample_rate * 100)}%</span>
                    </div>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <button type="button" className="btn-ghost" style={{ padding: '3px 8px', fontSize: 11.5 }} onClick={() => void handleToggleRule(rl)}>
                        {rl.enabled ? (lang === 'zh' ? '暂停' : 'Pause') : lang === 'zh' ? '启用' : 'Enable'}
                      </button>
                      <button type="button" className="btn-ghost" style={{ padding: '3px 8px', fontSize: 11.5, color: 'var(--rose)' }} onClick={() => void handleDeleteRule(rl.id)}>
                        {lang === 'zh' ? '删除' : 'Del'}
                      </button>
                    </div>
                  </div>
                  <div style={{ fontSize: 15, fontWeight: 650 }}>{rl.name}</div>
                  <div style={{ fontSize: 12, color: 'var(--ink-secondary)' }}>
                    Judge: <span className="mono">{rl.judge_template_id}</span> · {rl.auto_enqueue_on_fail ? (lang === 'zh' ? '低分自动进入人工复核台' : 'Auto-enqueue on fail') : ''}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </>
  );
}
