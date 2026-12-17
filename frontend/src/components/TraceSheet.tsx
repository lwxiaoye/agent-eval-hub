import { useEffect, useState } from 'react';
import { tr } from '../i18n';
import type { EvalResultRecord, LangMode } from '../types';

interface TraceSheetProps {
  lang: LangMode;
  result: EvalResultRecord;
  onClose: () => void;
}

export function TraceSheet({ lang, result, onClose }: TraceSheetProps) {
  const trials = result.trials || [];
  const defaultIdx = Math.max(
    0,
    trials.findIndex((t) => !t.passed),
  );
  const [selectedTrialIdx, setSelectedTrialIdx] = useState(defaultIdx);

  useEffect(() => {
    const idx = (result.trials || []).findIndex((t) => !t.passed);
    setSelectedTrialIdx(idx >= 0 ? idx : 0);
  }, [result.id, result.trials]);

  const activeTrial = trials.length > 0 ? trials[Math.min(selectedTrialIdx, trials.length - 1)] : null;
  const spans = activeTrial ? activeTrial.spans : result.spans || [];
  const scores = activeTrial ? activeTrial.scores : result.scores || [];
  const diagnosis = activeTrial ? activeTrial.diagnosis : result.diagnosis;
  const answerText = activeTrial ? activeTrial.answer : result.full_answer || result.answer_preview;
  const transcript = activeTrial ? activeTrial.transcript || [] : result.transcript || [];
  const toolCalls = activeTrial ? activeTrial.tool_calls : result.tool_calls || [];
  const chunks = activeTrial ? activeTrial.retrieved_chunks : result.retrieved_chunks || [];
  const outcomeChecks = activeTrial ? activeTrial.outcome_checks || [] : result.outcome_checks || [];
  const sandboxAudit = activeTrial ? activeTrial.sandbox_audit || [] : result.sandbox_audit || [];
  const latencyMs = activeTrial ? activeTrial.latency_ms : result.latency_ms;
  const steps = activeTrial ? activeTrial.steps : result.steps;
  const totalTokens = activeTrial ? activeTrial.total_tokens : result.total_tokens;
  const costUsd = activeTrial ? activeTrial.estimated_cost_usd ?? 0 : result.estimated_cost_usd ?? 0;
  const isPassed = activeTrial ? activeTrial.passed : result.passed;

  const totalMs = Math.max(
    1,
    ...spans.map((x) => Number(x.start_ms || 0) + Number(x.duration_ms || 0)),
    spans.reduce((s, x) => s + Number(x.duration_ms || 0), 0),
  );

  return (
    <aside className="sheet">
      <div style={{ padding: '18px 22px', borderBottom: '1px solid var(--border-soft)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
              {result.case_id} · {result.dataset_id}
            </span>
            <span className={`chip ${result.passed ? 'chip-jade' : 'chip-rose'}`}>
              {result.passed ? (lang === 'zh' ? '通过' : 'PASS') : lang === 'zh' ? '未通过' : 'FAIL'}
            </span>
            {trials.length > 1 && (
              <span className="chip mono" style={{ fontSize: 11 }}>
                pass@k {(result.pass_at_k * 100).toFixed(0)}% · pass^k {(result.pass_pow_k * 100).toFixed(0)}%
              </span>
            )}
          </div>
          <h3 style={{ margin: '4px 0 0', fontSize: 15, fontWeight: 650 }}>{result.case_title}</h3>
        </div>
        <button type="button" className="btn-ghost" onClick={onClose} style={{ padding: '5px 10px' }}>
          Esc ✕
        </button>
      </div>

      <div style={{ padding: '20px 22px', overflowY: 'auto', flex: 1 }}>
        {trials.length > 1 && (
          <div style={{ marginBottom: 14 }}>
            <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--ink-muted)', marginBottom: 6 }}>
              {lang === 'zh' ? `多轮稳定性试跑记录（共 ${trials.length} 轮）` : `Trial Snapshots (${trials.length} trials)`}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {trials.map((t, i) => (
                <button
                  key={t.trial_index}
                  type="button"
                  className={i === selectedTrialIdx ? 'btn-primary' : 'btn-ghost'}
                  style={{ padding: '4px 10px', fontSize: 11.5 }}
                  onClick={() => setSelectedTrialIdx(i)}
                >
                  #{t.trial_index} · {t.passed ? 'PASS' : 'FAIL'} ({(t.latency_ms / 1000).toFixed(2)}s)
                </button>
              ))}
            </div>
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 10, marginBottom: 16 }}>
          <div style={{ padding: 12, borderRadius: 12, background: 'var(--bg-subtle)' }}>
            <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{tr(lang, 'thLatency')}</div>
            <div className="mono" style={{ fontSize: 16, fontWeight: 650, marginTop: 2 }}>
              {(Number(latencyMs) / 1000).toFixed(2)}s
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 12, background: 'var(--bg-subtle)' }}>
            <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{tr(lang, 'thSteps')}</div>
            <div className="mono" style={{ fontSize: 16, fontWeight: 650, marginTop: 2 }}>
              {steps}
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 12, background: 'var(--bg-subtle)' }}>
            <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{tr(lang, 'thTokens')}</div>
            <div className="mono" style={{ fontSize: 16, fontWeight: 650, marginTop: 2 }}>
              {totalTokens}
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 12, background: 'var(--bg-subtle)' }}>
            <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{lang === 'zh' ? '预估成本' : 'Est. Cost'}</div>
            <div className="mono" style={{ fontSize: 16, fontWeight: 650, marginTop: 2, color: 'var(--slate-indigo)' }}>
              ${Number(costUsd).toFixed(4)}
            </div>
          </div>
        </div>

        <div
          style={{
            padding: '13px 15px',
            borderRadius: 12,
            background: isPassed ? 'var(--jade-soft)' : 'var(--rose-soft)',
            color: isPassed ? 'var(--jade)' : 'var(--rose)',
            fontSize: 13,
            marginBottom: 16,
          }}
        >
          <strong>{lang === 'zh' ? '诊断归因：' : 'Diagnosis: '}</strong>
          {diagnosis}
        </div>

        {result.prompt && (
          <div style={{ padding: '12px 14px', borderRadius: 12, background: 'var(--bg-subtle)', fontSize: 12.5, color: 'var(--ink-secondary)', marginBottom: 12 }}>
            <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--ink-muted)', marginBottom: 4 }}>
              {lang === 'zh' ? '输入 Prompt' : 'Input Prompt'}
            </div>
            <div style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{result.prompt}</div>
          </div>
        )}

        {transcript.length > 2 && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 8 }}>
              {lang === 'zh' ? `多轮对话记录 (${Math.ceil(transcript.length / 2)} 轮)` : `Multi-Turn Transcript (${transcript.length} msgs)`}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 240, overflowY: 'auto' }}>
              {transcript.map((m, idx) => (
                <div
                  key={idx}
                  style={{
                    padding: '8px 11px',
                    borderRadius: 10,
                    background: m.role === 'user' ? 'var(--bg-subtle)' : 'var(--bg-card)',
                    border: '1px solid var(--border-soft)',
                    fontSize: 12,
                  }}
                >
                  <div className="mono" style={{ fontSize: 10.5, fontWeight: 600, color: m.role === 'user' ? 'var(--slate-indigo)' : 'var(--jade)', marginBottom: 3 }}>
                    {m.role === 'user' ? 'USER' : 'ASSISTANT'} {m.turn ? `· Turn ${m.turn}` : ''}
                  </div>
                  <div style={{ whiteSpace: 'pre-wrap', color: 'var(--ink-secondary)' }}>{m.content}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {answerText && (
          <div style={{ padding: '12px 14px', borderRadius: 12, background: 'var(--bg-subtle)', fontSize: 12.5, color: 'var(--ink-secondary)', marginBottom: 16 }}>
            <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--ink-muted)', marginBottom: 4 }}>
              {lang === 'zh' ? '完整回答' : 'Full Answer'}
            </div>
            <div style={{ maxHeight: 220, overflowY: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{answerText}</div>
          </div>
        )}

        {scores.length > 0 && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 8 }}>
              {lang === 'zh' ? '评分项明细' : 'Scorer Breakdown'}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {scores.map((sc, idx) => (
                <div
                  key={`${sc.name}-${idx}`}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 8,
                    padding: '7px 10px',
                    borderRadius: 10,
                    background: 'var(--bg-subtle)',
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
                    <span
                      className={`chip ${
                        sc.status === 'skipped'
                          ? ''
                          : sc.status === 'error'
                            ? 'chip-rose'
                            : sc.passed
                              ? 'chip-jade'
                              : 'chip-rose'
                      }`}
                      style={{ fontSize: 10.5 }}
                    >
                      {sc.status === 'skipped' ? 'SKIPPED' : sc.status === 'error' ? 'ERROR' : sc.passed ? 'PASS' : 'FAIL'}
                    </span>
                    <span className="mono" style={{ fontWeight: 600 }}>
                      {sc.name}
                    </span>
                    {sc.hard_gate && (
                      <span className="chip chip-indigo" style={{ fontSize: 10 }}>
                        HARD
                      </span>
                    )}
                  </div>
                  <span style={{ color: 'var(--ink-muted)', fontSize: 11.5, textAlign: 'right' }}>{sc.reason}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {outcomeChecks.length > 0 && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 8 }}>
              {lang === 'zh' ? `沙盒终端状态校验 (${outcomeChecks.length})` : `Sandbox Outcome Verifiers (${outcomeChecks.length})`}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {outcomeChecks.map((oc, idx) => (
                <div
                  key={`${oc.name}-${idx}`}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 8,
                    padding: '7px 10px',
                    borderRadius: 10,
                    background: 'var(--bg-subtle)',
                    border: '1px solid var(--border-soft)',
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
                    <span className={`chip ${oc.status === 'error' ? 'chip-rose' : oc.passed ? 'chip-jade' : 'chip-rose'}`} style={{ fontSize: 10.5 }}>
                      {oc.status === 'error' ? 'ERROR' : oc.passed ? 'VERIFIED' : 'FAILED'}
                    </span>
                    <span className="mono" style={{ fontWeight: 600 }}>{oc.name}</span>
                  </div>
                  <span style={{ color: 'var(--ink-muted)', fontSize: 11.5, textAlign: 'right' }}>{oc.reason}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {sandboxAudit.length > 0 && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 6 }}>
              {lang === 'zh' ? `容器沙盒审计日志 (${sandboxAudit.length})` : `Sandbox Audit Trail (${sandboxAudit.length})`}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 190, overflowY: 'auto' }}>
              {sandboxAudit.map((entry, idx) => (
                <pre
                  key={idx}
                  className="mono"
                  style={{
                    margin: 0,
                    padding: '7px 10px',
                    borderRadius: 10,
                    background: 'var(--bg-subtle)',
                    fontSize: 11,
                    overflowX: 'auto',
                  }}
                >
                  {JSON.stringify(entry)}
                </pre>
              ))}
            </div>
          </div>
        )}

        {toolCalls.length > 0 && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 6 }}>
              {lang === 'zh' ? `工具调用轨迹 (${toolCalls.length})` : `Tool Calls (${toolCalls.length})`}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {toolCalls.map((tc, i) => (
                <pre
                  key={i}
                  className="mono"
                  style={{
                    margin: 0,
                    padding: '8px 10px',
                    borderRadius: 10,
                    background: 'var(--bg-subtle)',
                    fontSize: 11.5,
                    overflowX: 'auto',
                  }}
                >
                  {JSON.stringify(tc, null, 2)}
                </pre>
              ))}
            </div>
          </div>
        )}

        {chunks.length > 0 && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 6 }}>
              {lang === 'zh' ? `召回切片 (${chunks.length})` : `Retrieved Chunks (${chunks.length})`}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {chunks.map((ch, i) => (
                <div key={i} style={{ padding: '8px 10px', borderRadius: 10, background: 'var(--bg-subtle)', fontSize: 11.5 }}>
                  <div className="mono" style={{ color: 'var(--ink-muted)', marginBottom: 2 }}>
                    #{i + 1} · space={String(ch.space || ch.namespace || 'default')} · score={String(ch.score ?? '-')}
                  </div>
                  <div style={{ color: 'var(--ink-secondary)' }}>{String(ch.text || '')}</div>
                </div>
              ))}
            </div>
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
              <div key={sp.span_id} style={{ paddingLeft: sp.parent_id ? 14 : 0 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                  <span className="mono" style={{ fontWeight: 500 }}>
                    {sp.parent_id ? '└ ' : ''}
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
