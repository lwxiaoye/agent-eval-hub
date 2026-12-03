import { useEffect, useState } from 'react';
import { evalApi } from '../api';
import { tr } from '../i18n';
import type { DiagnoseResponse, EvalResultRecord, EvalRunInfo, IngestedTraceInfo, LangMode } from '../types';

interface TracesViewProps {
  lang: LangMode;
  run: EvalRunInfo | null;
  diagnosis: DiagnoseResponse | null;
  onRunDiagnose: () => void;
  onInspectTrace: (r: EvalResultRecord) => void;
}

export function TracesView({ lang, run, diagnosis, onRunDiagnose, onInspectTrace }: TracesViewProps) {
  const [tab, setTab] = useState<'eval' | 'otlp'>('eval');
  const [otlpTraces, setOtlpTraces] = useState<IngestedTraceInfo[]>([]);
  const [loadingOtlp, setLoadingOtlp] = useState(false);

  useEffect(() => {
    if (tab !== 'otlp') return;
    setLoadingOtlp(true);
    evalApi
      .listIngestedTraces(50)
      .then((res) => setOtlpTraces(res.items))
      .catch(() => setOtlpTraces([]))
      .finally(() => setLoadingOtlp(false));
  }, [tab]);

  const results = run?.results || [];
  const fails = results.filter((r) => !r.passed);
  const passText = lang === 'zh' ? '通过' : 'PASS';
  const failText = lang === 'zh' ? '未通过' : 'FAIL';

  return (
    <>
      <div className="card anim-in" style={{ padding: '20px 24px', marginBottom: 16, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 15.5, fontWeight: 650 }}>{tr(lang, 'tracesTitle')}</h2>
          <div style={{ fontSize: 12.5, color: 'var(--ink-muted)', marginTop: 3 }}>
            {tab === 'eval'
              ? tr(lang, 'tracesSub')
              : lang === 'zh'
                ? '标准 OpenTelemetry OTLP/HTTP JSON 接收端点：POST /api/otel/v1/traces（支持自动关联评测用例嵌套 Span）'
                : 'Standard OTLP/HTTP JSON endpoint: POST /api/otel/v1/traces'}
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
                  <div style={{ fontSize: 13, fontWeight: 650, color: 'var(--slate-indigo)', marginBottom: 6 }}>
                    {lang === 'zh' ? 'Eval Agent 智能归因报告' : 'Eval Agent Diagnosis'} · {diagnosis.run_id}
                  </div>
                  <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12.5, color: 'var(--ink-secondary)' }}>
                    {diagnosis.recommendations.map((rec, i) => (
                      <li key={i} style={{ margin: '3px 0' }}>
                        {rec}
                      </li>
                    ))}
                  </ul>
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
          {loadingOtlp ? (
            <div className="card" style={{ padding: 36, textAlign: 'center', color: 'var(--ink-muted)' }}>
              {lang === 'zh' ? '正在加载 OTLP 上报链路...' : 'Loading OTLP traces...'}
            </div>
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
              {otlpTraces.map((t) => {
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
                        passed: t.status === 'ok',
                        hard_gate_passed: t.status === 'ok',
                        pass_at_k: 1,
                        pass_pow_k: 1,
                        latency_ms: t.total_duration_ms,
                        steps: spans.length,
                        total_tokens: t.total_tokens,
                        estimated_cost_usd: t.estimated_cost_usd,
                        diagnosis: `OTLP Service: ${t.service_name} · ${spans.length} nested spans${t.session_id ? ` · Session ${t.session_id}` : ''}`,
                        answer_preview: '',
                        scores: [],
                        spans,
                      })
                    }
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', marginBottom: 8 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <span className={`chip ${t.status === 'ok' ? 'chip-jade' : 'chip-rose'}`}>{t.status.toUpperCase()}</span>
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
    </>
  );
}
