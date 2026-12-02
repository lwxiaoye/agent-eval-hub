import { tr } from '../i18n';
import type { EvalResultRecord, LangMode } from '../types';

interface TraceSheetProps {
  lang: LangMode;
  result: EvalResultRecord;
  onClose: () => void;
}

export function TraceSheet({ lang, result, onClose }: TraceSheetProps) {
  const spans = result.spans || [];
  const totalMs = spans.reduce((s, x) => s + Number(x.duration_ms || 0), 0) || 1;
  return (
    <aside className="sheet">
      <div style={{ padding: '18px 22px', borderBottom: '1px solid var(--border-soft)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
              {result.case_id} · {result.dataset_id}
            </span>
            <span className={`chip ${result.passed ? 'chip-jade' : 'chip-rose'}`}>
              {result.passed ? (lang === 'zh' ? '通过' : 'PASS') : lang === 'zh' ? '未通过' : 'FAIL'}
            </span>
          </div>
          <h3 style={{ margin: '4px 0 0', fontSize: 15, fontWeight: 650 }}>{result.case_title}</h3>
        </div>
        <button type="button" className="btn-ghost" onClick={onClose} style={{ padding: '5px 10px' }}>
          Esc ✕
        </button>
      </div>

      <div style={{ padding: '20px 22px', overflowY: 'auto', flex: 1 }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 10, marginBottom: 16 }}>
          <div style={{ padding: 12, borderRadius: 12, background: 'var(--bg-subtle)' }}>
            <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{tr(lang, 'thLatency')}</div>
            <div className="mono" style={{ fontSize: 18, fontWeight: 650, marginTop: 2 }}>
              {(Number(result.latency_ms) / 1000).toFixed(2)}s
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 12, background: 'var(--bg-subtle)' }}>
            <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{tr(lang, 'thSteps')}</div>
            <div className="mono" style={{ fontSize: 18, fontWeight: 650, marginTop: 2 }}>
              {result.steps}
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 12, background: 'var(--bg-subtle)' }}>
            <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{tr(lang, 'thTokens')}</div>
            <div className="mono" style={{ fontSize: 18, fontWeight: 650, marginTop: 2 }}>
              {result.total_tokens}
            </div>
          </div>
        </div>

        <div
          style={{
            padding: '13px 15px',
            borderRadius: 12,
            background: result.passed ? 'var(--jade-soft)' : 'var(--rose-soft)',
            color: result.passed ? 'var(--jade)' : 'var(--rose)',
            fontSize: 13,
            marginBottom: 16,
          }}
        >
          <strong>{lang === 'zh' ? '诊断归因：' : 'Diagnosis: '}</strong>
          {result.diagnosis}
        </div>

        {result.answer_preview && (
          <div style={{ padding: '12px 14px', borderRadius: 12, background: 'var(--bg-subtle)', fontSize: 12.5, color: 'var(--ink-secondary)', marginBottom: 18 }}>
            <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--ink-muted)', marginBottom: 4 }}>
              {lang === 'zh' ? '回答预览' : 'Answer Preview'}
            </div>
            {result.answer_preview}
          </div>
        )}

        <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 10 }}>
          {lang === 'zh' ? '全链路 Span 耗时瀑布流' : 'OpenTelemetry Span Waterfall'}
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {spans.map((sp) => {
            const left = Math.min(96, (Number(sp.start_ms || 0) / totalMs) * 100);
            const w = Math.min(100 - left, Math.max(4, (Number(sp.duration_ms || 0) / totalMs) * 100));
            const col = sp.kind === 'err' ? 'var(--rose)' : sp.kind === 'llm' ? 'var(--slate-indigo)' : sp.kind === 'tool' ? 'var(--iris)' : 'var(--mineral-teal)';
            return (
              <div key={sp.span_id}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                  <span className="mono" style={{ fontWeight: 500 }}>
                    {sp.name}
                  </span>
                  <span className="mono" style={{ color: 'var(--ink-muted)' }}>
                    {sp.duration_ms}ms
                  </span>
                </div>
                <div style={{ position: 'relative', height: 9, borderRadius: 999, background: 'var(--bg-subtle)', overflow: 'hidden' }}>
                  <div style={{ position: 'absolute', left: `${left.toFixed(1)}%`, width: `${w.toFixed(1)}%`, top: 0, bottom: 0, background: col, borderRadius: 999 }} />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </aside>
  );
}
