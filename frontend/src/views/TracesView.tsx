import { tr } from '../i18n';
import type { DiagnoseResponse, EvalResultRecord, EvalRunInfo, LangMode } from '../types';

interface TracesViewProps {
  lang: LangMode;
  run: EvalRunInfo | null;
  diagnosis: DiagnoseResponse | null;
  onRunDiagnose: () => void;
  onInspectTrace: (r: EvalResultRecord) => void;
}

export function TracesView({ lang, run, diagnosis, onRunDiagnose, onInspectTrace }: TracesViewProps) {
  if (!run) {
    return (
      <div className="card anim-in" style={{ padding: 40, textAlign: 'center', color: 'var(--ink-muted)' }}>
        {lang === 'zh' ? '暂无链路诊断记录，请先发起评测。' : 'No traces yet.'}
      </div>
    );
  }

  const results = run.results || [];
  const fails = results.filter((r) => !r.passed);
  const passText = lang === 'zh' ? '通过' : 'PASS';
  const failText = lang === 'zh' ? '未通过' : 'FAIL';

  return (
    <>
      <div className="card anim-in" style={{ padding: '20px 24px', marginBottom: 16, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 15.5, fontWeight: 650 }}>{tr(lang, 'tracesTitle')}</h2>
          <div style={{ fontSize: 12.5, color: 'var(--ink-muted)', marginTop: 3 }}>{tr(lang, 'tracesSub')}</div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <button type="button" className="btn-ghost" onClick={onRunDiagnose}>
            Eval Agent {lang === 'zh' ? '一键归因' : 'Diagnose'}
          </button>
          <span className={`chip ${fails.length ? 'chip-rose' : 'chip-jade'}`}>
            {fails.length} {lang === 'zh' ? '条未通过' : 'fails'}
          </span>
        </div>
      </div>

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
  );
}
