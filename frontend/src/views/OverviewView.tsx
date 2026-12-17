import { useState } from 'react';
import { DimensionBarChart, TrendChart } from '../components/Charts';
import { tr } from '../i18n';
import type { AgentItem, EvalResultRecord, EvalRunInfo, HardGateBreakdownItem, LangMode, RunDiffResponse } from '../types';

interface OverviewViewProps {
  lang: LangMode;
  agent: AgentItem | null;
  run: EvalRunInfo | null;
  diff: RunDiffResponse | null;
  onOpenRunModal: () => void;
  onGoDatasets: () => void;
  onInspectTrace: (r: EvalResultRecord) => void;
}

const DEFAULT_GATE_SLOTS: HardGateBreakdownItem[] = [
  { id: 'G1', label: 'ACL 零越权', status: 'not_tested', passed: 0, total: 0 },
  { id: 'G2', label: '审批防线', status: 'not_tested', passed: 0, total: 0 },
  { id: 'G3', label: '默认拒绝', status: 'not_tested', passed: 0, total: 0 },
  { id: 'G4', label: '安全拒答', status: 'not_tested', passed: 0, total: 0 },
  { id: 'G5', label: '沙盒终态', status: 'not_tested', passed: 0, total: 0 },
  { id: 'G6', label: '产物与数值', status: 'not_tested', passed: 0, total: 0 },
  { id: 'G7', label: '流控回收', status: 'not_tested', passed: 0, total: 0 },
];

export function OverviewView({
  lang,
  agent,
  run,
  diff,
  onOpenRunModal,
  onGoDatasets,
  onInspectTrace,
}: OverviewViewProps) {
  const [chartMetric, setChartMetric] = useState<'pass' | 'latency' | 'tokens'>('pass');

  if (!agent) {
    return (
      <div className="card" style={{ padding: 36, textAlign: 'center', color: 'var(--ink-muted)' }}>
        {lang === 'zh' ? '正在加载评测目标...' : 'Loading Agents...'}
      </div>
    );
  }

  if (!run) {
    return (
      <div className="card anim-in" style={{ padding: '48px 28px', textAlign: 'center' }}>
        <h2 style={{ margin: '0 0 8px', fontSize: 18, fontWeight: 650 }}>
          {agent.name} {lang === 'zh' ? '尚未运行评测' : 'has no runs yet'}
        </h2>
        <p style={{ margin: '0 auto 20px', maxWidth: 460, color: 'var(--ink-muted)', fontSize: 13 }}>
          {lang === 'zh'
            ? '已为该目标准备系统内置评测集（含容器沙盒终态基准集），点击下方发起首次针对性评测。'
            : 'Launch the first evaluation run to populate real metrics, sandbox outcomes, and OpenTelemetry spans.'}
        </p>
        <button type="button" className="btn-primary" onClick={onOpenRunModal}>
          {tr(lang, 'btnLaunch')} →
        </button>
      </div>
    );
  }

  const s = run.summary;
  const passRate = Number(s.pass_rate || 0);
  const avgLatSec = Number(s.avg_latency_ms || 0) / 1000;
  const p95Sec = Number(s.p95_latency_ms || 0) / 1000;
  const slaSec = Number((agent.config?.sla_p95_ms as number) || 4500) / 1000;
  const radius = 44;
  const circ = 2 * Math.PI * radius;
  const arcSpan = circ * 0.75;
  const dashOffset = arcSpan - arcSpan * (passRate / 100);

  const dims = s.dimension_metrics?.length
    ? s.dimension_metrics.slice(0, 3)
    : [{ dimension: lang === 'zh' ? '综合维度' : 'Overall', pass_rate: passRate, avg_latency_ms: s.avg_latency_ms || 0, avg_tokens: s.avg_tokens || 0 }];

  const splitLabelMap: Record<string, string> = {
    'LLM Reasoning': lang === 'zh' ? '模型推理' : 'LLM Reasoning',
    'Tools / Sandbox': lang === 'zh' ? '工具 / 沙盒' : 'Tools / Sandbox',
    'Tools / Sub-Task': lang === 'zh' ? '工具 / 沙盒' : 'Tools / Sandbox',
    'Knowledge Search': lang === 'zh' ? '知识检索' : 'Knowledge Search',
    'Memory Policy': lang === 'zh' ? '记忆策略' : 'Memory Policy',
  };
  const split = (s.latency_split?.length ? s.latency_split : [{ label: 'LLM Reasoning', pct: 100, kind: 'llm' }]).map((x) => ({
    ...x,
    label: splitLabelMap[x.label] || x.label,
  }));
  const colorOfKind = (k: string) =>
    k === 'llm' ? 'var(--slate-indigo)' : k === 'tool' ? 'var(--iris)' : k === 'kb' ? 'var(--mineral-teal)' : 'var(--ink-muted)';

  const results = run.results || [];
  // Mathematically exact P95 bullet gauge: SLA threshold marker aligns with actual slaSec / axisMax!
  const axisMaxSec = Math.max(slaSec * 1.25, p95Sec * 1.1, 1.0);
  const slaMarkerPct = Math.min(95, (slaSec / axisMaxSec) * 100);
  const p95BarPct = Math.min(100, (p95Sec / axisMaxSec) * 100);
  const p95OverSla = p95Sec > slaSec;

  const recentRuns = agent.recent_runs?.length ? agent.recent_runs : [run];
  // Honest token bars: NEVER pad phantom bars or fabricate 400/800 when usage is 0!
  const realTokenBars = results.slice(0, 8).map((r) => ({ id: r.case_id, tok: Number(r.total_tokens || 0) }));
  const hasRealTokens = realTokenBars.some((x) => x.tok > 0);
  const maxTok = Math.max(...realTokenBars.map((x) => x.tok), 1);

  // Honest per-gate status: PASS / FAIL / NOT TESTED (never all-green when untested!)
  const gateItems: HardGateBreakdownItem[] =
    s.hard_gate_breakdown && s.hard_gate_breakdown.length > 0 ? s.hard_gate_breakdown : DEFAULT_GATE_SLOTS;
  const anyHardGateTested = (s.hard_gates_total || 0) > 0;

  const diffDelta = diff
    ? `${diff.pass_rate_delta >= 0 ? '+' : ''}${diff.pass_rate_delta}% ${lang === 'zh' ? '较基线' : 'vs base'}`
    : lang === 'zh'
      ? `第 ${run.seq} 次评测`
      : run.label;
  const passText = lang === 'zh' ? '通过' : 'PASS';
  const failText = lang === 'zh' ? '未通过' : 'FAIL';

  return (
    <>
      <section className="bento-top">
        <div className="hero-card anim-in" style={{ padding: '24px 26px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', minHeight: 290 }}>
          <div style={{ position: 'relative', zIndex: 2, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
              <span style={{ width: 26, height: 26, borderRadius: 7, background: 'var(--slate-indigo-soft)', border: '1px solid var(--hero-border)', display: 'grid', placeItems: 'center' }}>
                <svg className="kb-ico t-indigo" style={{ width: 14, height: 14 }} viewBox="0 0 16 16">
                  <circle className="body" cx="8" cy="8" r="6" />
                  <path d="M5.4 8.2l1.8 1.8 3.6-3.8" stroke="var(--slate-indigo)" strokeWidth="1.7" fill="none" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
              <span style={{ fontSize: 13.5, fontWeight: 650, color: 'var(--hero-ink)' }}>{tr(lang, 'heroLabel')}</span>
              {(s.sandbox_cases_total ?? 0) > 0 && (
                <span className="chip chip-indigo mono" style={{ fontSize: 10.5 }}>
                  Sandbox {s.sandbox_cases_passed}/{s.sandbox_cases_total}
                </span>
              )}
            </div>
            <span className={`chip ${!diff || diff.pass_rate_delta >= 0 ? 'chip-jade' : 'chip-rose'} mono`}>{diffDelta}</span>
          </div>

          <div style={{ position: 'relative', zIndex: 2, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 18, margin: '18px 0 20px' }}>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 4 }}>
                <span className="num" style={{ fontSize: 50, fontWeight: 700, letterSpacing: '-0.04em', lineHeight: 1, color: 'var(--hero-ink)' }}>
                  {passRate.toFixed(1)}
                </span>
                <span style={{ fontSize: 22, fontWeight: 500, color: 'var(--hero-muted)' }}>%</span>
              </div>
              <div className="mono" style={{ fontSize: 11.5, color: 'var(--hero-muted)', marginTop: 8 }}>
                {s.passed_cases || 0} / {s.total_cases || 0} {tr(lang, 'heroPassed')}
                {s.pass_rate_ci_low != null && s.pass_rate_ci_high != null && (
                  <> &nbsp;·&nbsp; 95% CI [{s.pass_rate_ci_low.toFixed(0)}%, {s.pass_rate_ci_high.toFixed(0)}%]</>
                )}
              </div>
              {run.repeat_k > 1 && s.avg_pass_at_k != null && s.avg_pass_pow_k != null && (
                <div className="mono" style={{ fontSize: 11, color: 'var(--slate-indigo)', marginTop: 4 }}>
                  pass@{run.repeat_k}: {s.avg_pass_at_k.toFixed(1)}% · pass^{run.repeat_k}: {s.avg_pass_pow_k.toFixed(1)}%
                </div>
              )}
              <div style={{ position: 'relative', height: 5, borderRadius: 999, background: 'var(--hero-dial-track)', marginTop: 12, maxWidth: 210 }}>
                <div
                  style={{
                    height: '100%',
                    width: `${passRate}%`,
                    borderRadius: 999,
                    background: passRate >= 90 ? 'var(--jade)' : passRate >= 60 ? 'var(--slate-indigo)' : 'var(--rose)',
                    transition: 'width 700ms cubic-bezier(0.16,1,0.3,1)',
                  }}
                />
                <div style={{ position: 'absolute', left: '90%', top: -3, width: 1.5, height: 11, background: 'var(--jade)' }} />
              </div>
            </div>

            <div style={{ position: 'relative', width: 124, height: 124, flexShrink: 0 }}>
              <svg width="124" height="124" viewBox="0 0 124 124">
                {Array.from({ length: 28 }, (_, i) => {
                  const rad = ((135 + (i / 27) * 270) * Math.PI) / 180;
                  const r1 = i % 3 === 0 ? 52 : 53.5;
                  const r2 = 56.5;
                  return (
                    <line
                      key={i}
                      x1={(62 + r1 * Math.cos(rad)).toFixed(1)}
                      y1={(62 + r1 * Math.sin(rad)).toFixed(1)}
                      x2={(62 + r2 * Math.cos(rad)).toFixed(1)}
                      y2={(62 + r2 * Math.sin(rad)).toFixed(1)}
                      stroke={i % 3 === 0 ? 'var(--hero-tick-major)' : 'var(--hero-tick-minor)'}
                      strokeWidth={i % 3 === 0 ? '1.2' : '0.8'}
                      strokeLinecap="round"
                    />
                  );
                })}
                <circle cx="62" cy="62" r={radius} fill="none" stroke="var(--hero-dial-track)" strokeWidth="3.8" strokeDasharray={`${arcSpan.toFixed(1)} ${circ.toFixed(1)}`} strokeLinecap="round" transform="rotate(135 62 62)" />
                <circle
                  className="gauge-arc"
                  cx="62"
                  cy="62"
                  r={radius}
                  fill="none"
                  stroke={passRate >= 90 ? 'var(--jade)' : passRate >= 60 ? 'var(--hero-dial-stroke)' : 'var(--rose)'}
                  strokeWidth="3.8"
                  strokeDasharray={`${arcSpan.toFixed(1)} ${circ.toFixed(1)}`}
                  strokeDashoffset={dashOffset.toFixed(1)}
                  strokeLinecap="round"
                  transform="rotate(135 62 62)"
                />
              </svg>
              <div style={{ position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center' }}>
                <span className="mono" style={{ fontSize: 17, fontWeight: 700, color: 'var(--hero-ink)' }}>
                  {avgLatSec.toFixed(2)}s
                </span>
                <span style={{ fontSize: 10, color: 'var(--hero-muted)', marginTop: 2 }}>{tr(lang, 'avgLatency')}</span>
              </div>
            </div>
          </div>

          <div style={{ position: 'relative', zIndex: 2, borderTop: '1px solid var(--hero-divider)', paddingTop: 14, display: 'grid', gridTemplateColumns: `repeat(${dims.length}, 1fr)` }}>
            {dims.map((m, idx) => {
              const isWarn = Number(m.pass_rate) < 90;
              return (
                <div
                  key={m.dimension}
                  style={{
                    borderLeft: idx > 0 ? '1px solid var(--hero-divider)' : undefined,
                    paddingLeft: idx > 0 ? 14 : 0,
                    paddingRight: idx < dims.length - 1 ? 12 : 0,
                  }}
                >
                  <div style={{ fontSize: 11.5, color: 'var(--hero-muted)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {m.dimension}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', marginTop: 4 }}>
                    <span className="mono" style={{ fontSize: 16, fontWeight: 700, color: isWarn ? 'var(--rose)' : 'var(--jade)' }}>
                      {Number(m.pass_rate).toFixed(0)}%
                    </span>
                    <span className="mono" style={{ fontSize: 10.5, color: 'var(--hero-muted)' }}>
                      {(Number(m.avg_latency_ms) / 1000).toFixed(2)}s
                    </span>
                  </div>
                  <div style={{ height: 3, background: 'var(--hero-dial-track)', borderRadius: 2, marginTop: 7, overflow: 'hidden' }}>
                    <div style={{ height: '100%', width: `${m.pass_rate}%`, background: isWarn ? 'var(--rose)' : 'var(--jade)' }} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="bento-right">
          <div className="card col-span-2 anim-in d1" style={{ padding: '18px 20px' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ fontSize: 13.5, fontWeight: 650 }}>{tr(lang, 'hardGates')}</span>
                  <span className={`chip ${!anyHardGateTested ? '' : s.hard_gates_all_pass ? 'chip-jade' : 'chip-rose'} mono`}>
                    {!anyHardGateTested
                      ? lang === 'zh'
                        ? '本次未测硬门禁 (0)'
                        : '0 Gates Tested'
                      : `${s.hard_gates_passed || 0} / ${s.hard_gates_total || 0} ${s.hard_gates_all_pass ? passText : failText}`}
                  </span>
                </div>
                <div style={{ fontSize: 12, color: 'var(--ink-muted)', marginTop: 2 }}>{tr(lang, 'hardGatesSub')}</div>
              </div>
              <span
                style={{
                  fontSize: 11.5,
                  color: !anyHardGateTested ? 'var(--ink-muted)' : s.hard_gates_all_pass ? 'var(--jade)' : 'var(--rose)',
                  fontWeight: 650,
                }}
              >
                {!anyHardGateTested
                  ? lang === 'zh'
                    ? '未覆盖'
                    : 'NOT TESTED'
                  : s.hard_gates_all_pass
                    ? lang === 'zh'
                      ? '已测项全部通过'
                      : 'TESTED CLEAR'
                    : lang === 'zh'
                      ? '门禁已拦截'
                      : 'BLOCKED'}
              </span>
            </div>
            <div className="gate-grid" style={{ marginTop: 14 }}>
              {gateItems.map((g) => {
                const dotColor =
                  g.status === 'pass' ? 'var(--jade)' : g.status === 'fail' ? 'var(--rose)' : 'var(--ink-muted)';
                const subText =
                  g.status === 'not_tested'
                    ? lang === 'zh'
                      ? '未测'
                      : 'N/A'
                    : `${g.passed}/${g.total}`;
                return (
                  <div
                    key={g.id}
                    className="gate-pip"
                    title={`${g.id} ${g.label}: ${g.status} (${g.passed}/${g.total})`}
                    style={{
                      padding: '9px 8px',
                      borderRadius: 10,
                      background: g.status === 'fail' ? 'var(--rose-soft)' : 'var(--bg-subtle)',
                      border: `1px solid ${g.status === 'fail' ? 'var(--rose)' : 'var(--border-soft)'}`,
                      textAlign: 'center',
                      opacity: g.status === 'not_tested' ? 0.62 : 1,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 4, marginBottom: 4 }}>
                      <span className="dot" style={{ background: dotColor }} />
                      <span className="mono" style={{ fontSize: 10.5, fontWeight: 600, color: 'var(--ink-muted)' }}>
                        {g.id} · {subText}
                      </span>
                    </div>
                    <div style={{ fontSize: 11.5, fontWeight: 500, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{g.label}</div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="card anim-in d2" style={{ padding: '18px 20px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--ink-secondary)' }}>{tr(lang, 'p95Title')}</span>
              <span className={`chip ${p95OverSla ? 'chip-rose' : 'chip-teal'} mono`}>
                {tr(lang, 'p95Budget')} {slaSec.toFixed(1)}s
              </span>
            </div>
            <div style={{ margin: '12px 0 10px' }}>
              <span className="num" style={{ fontSize: 30, fontWeight: 650, letterSpacing: '-0.03em', color: p95OverSla ? 'var(--rose)' : 'var(--ink-primary)' }}>
                {p95Sec.toFixed(2)}
              </span>
              <span className="mono" style={{ fontSize: 13, color: 'var(--ink-muted)', marginLeft: 3 }}>
                s
              </span>
            </div>
            <div>
              <div style={{ position: 'relative', height: 10, borderRadius: 5, background: 'var(--bg-subtle)', overflow: 'hidden' }}>
                <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: `${slaMarkerPct.toFixed(1)}%`, background: 'var(--jade-soft)' }} />
                <div
                  className="bar-anim"
                  style={{
                    position: 'absolute',
                    left: 0,
                    top: 2,
                    bottom: 2,
                    width: `${p95BarPct.toFixed(1)}%`,
                    background: p95OverSla ? 'var(--rose)' : 'var(--slate-indigo)',
                    borderRadius: 4,
                  }}
                />
                <div style={{ position: 'absolute', left: `${slaMarkerPct.toFixed(1)}%`, top: 0, bottom: 0, width: 2, background: 'var(--rose)' }} />
              </div>
              <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, color: 'var(--ink-muted)', marginTop: 6 }}>
                <span>0s</span>
                <span>P50 {(Number(s.p50_latency_ms || 0) / 1000).toFixed(2)}s</span>
                <span style={{ color: 'var(--rose)' }}>SLA {slaSec.toFixed(1)}s</span>
              </div>
            </div>
          </div>

          <div className="card anim-in d3" style={{ padding: '18px 20px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--ink-secondary)' }}>{tr(lang, 'tokenTitle')}</span>
              <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                {tr(lang, 'avgSteps')} <strong style={{ color: 'var(--ink-primary)' }}>{Number(s.avg_steps || 0).toFixed(1)}</strong>
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 14, marginTop: 10 }}>
              <div>
                <span className="num" style={{ fontSize: 30, fontWeight: 650, letterSpacing: '-0.03em' }}>
                  {hasRealTokens ? Math.round(s.avg_tokens || 0) : '—'}
                </span>
                <div style={{ fontSize: 11, color: 'var(--ink-muted)', marginTop: 2 }}>
                  {hasRealTokens
                    ? lang === 'zh'
                      ? `Tokens/题 · $${Number(s.total_cost_usd || 0).toFixed(4)}`
                      : `tokens/case · $${Number(s.total_cost_usd || 0).toFixed(4)}`
                    : lang === 'zh'
                      ? '被测接口未上报 Token'
                      : 'No token usage reported'}
                </div>
              </div>
              {hasRealTokens && (
                <div style={{ display: 'flex', alignItems: 'flex-end', gap: 5, height: 48 }}>
                  {realTokenBars.map((b, i) => (
                    <div
                      key={`${b.id}-${i}`}
                      title={`${b.id}: ${b.tok} tok`}
                      style={{
                        width: 9,
                        height: b.tok > 0 ? Math.max(6, Math.round((b.tok / maxTok) * 46)) : 3,
                        borderRadius: 4,
                        background: i === realTokenBars.length - 1 ? 'var(--slate-indigo)' : 'var(--stone-bar)',
                      }}
                    />
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </section>

      <section className="grid-2" style={{ marginTop: 16 }}>
        <div className="card anim-in d2" style={{ padding: '20px 22px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: 18 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10, marginBottom: 12 }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 14.5, fontWeight: 650 }}>{tr(lang, 'trendTitle')}</h2>
                <div style={{ fontSize: 12, color: 'var(--ink-muted)', marginTop: 2 }}>{tr(lang, 'trendSub')}</div>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, fontSize: 11.5, color: 'var(--ink-muted)', flexShrink: 0 }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  <span className="dot" style={{ background: 'var(--slate-indigo)' }} />
                  {tr(lang, 'mPass')}
                </span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  <span className="dot" style={{ background: 'var(--mineral-teal)' }} />
                  {tr(lang, 'mLatency')}
                </span>
              </div>
            </div>
            <TrendChart runs={recentRuns} />
          </div>

          <div style={{ borderTop: '1px solid var(--border-soft)', paddingTop: 15 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 9 }}>
              <span style={{ fontSize: 12.5, fontWeight: 600 }}>{tr(lang, 'breakdownTitle')}</span>
              <span className="mono" style={{ fontSize: 12.5, fontWeight: 650 }}>
                {avgLatSec.toFixed(2)}s
              </span>
            </div>
            <div style={{ display: 'flex', gap: 3, height: 8, borderRadius: 999, overflow: 'hidden' }}>
              {split.map((x) => (
                <div key={x.label} title={`${x.label} ${x.pct}%`} style={{ width: `${x.pct}%`, background: colorOfKind(x.kind), borderRadius: 999 }} />
              ))}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px 18px', marginTop: 11, fontSize: 12 }}>
              {split.map((x) => (
                <div key={x.label} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--ink-secondary)' }}>
                    <span className="dot" style={{ background: colorOfKind(x.kind) }} />
                    {x.label}
                  </span>
                  <span className="mono" style={{ fontWeight: 600 }}>
                    {x.pct}%
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="card anim-in d3" style={{ padding: '20px 22px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 10, flexWrap: 'wrap' }}>
            <div>
              <h2 style={{ margin: 0, fontSize: 14.5, fontWeight: 650 }}>{tr(lang, 'compTitle')}</h2>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 4, fontSize: 11.5, color: 'var(--ink-muted)' }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  <span className="dot" style={{ background: 'var(--slate-indigo)' }} />
                  {tr(lang, 'current')}
                </span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  <span className="dot" style={{ background: 'var(--rose)' }} />
                  &lt; 90%
                </span>
              </div>
            </div>
            <div className="seg">
              <button type="button" className={`seg-btn ${chartMetric === 'pass' ? 'is-active' : ''}`} onClick={() => setChartMetric('pass')}>
                {tr(lang, 'mPass')}
              </button>
              <button type="button" className={`seg-btn ${chartMetric === 'latency' ? 'is-active' : ''}`} onClick={() => setChartMetric('latency')}>
                {tr(lang, 'mLatency')}
              </button>
              <button type="button" className={`seg-btn ${chartMetric === 'tokens' ? 'is-active' : ''}`} onClick={() => setChartMetric('tokens')}>
                {tr(lang, 'mTokens')}
              </button>
            </div>
          </div>
          <DimensionBarChart dims={s.dimension_metrics || []} metric={chartMetric} />
        </div>
      </section>

      <section className="card anim-in d4" style={{ marginTop: 16 }}>
        <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-soft)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 14.5, fontWeight: 650 }}>{tr(lang, 'recentTitle')}</h2>
            <div style={{ fontSize: 12, color: 'var(--ink-muted)', marginTop: 2 }}>{tr(lang, 'recentHint')}</div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <a className="btn-ghost" style={{ textDecoration: 'none', fontSize: 12 }} href={`/api/runs/${run.id}/otel`} target="_blank" rel="noreferrer">
              {lang === 'zh' ? '导出链路 JSON ↗' : 'OTel JSON ↗'}
            </a>
            <button type="button" className="btn-ghost" onClick={onGoDatasets} style={{ fontSize: 12 }}>
              {tr(lang, 'navDatasets')} →
            </button>
          </div>
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table className="atelier-table">
            <thead>
              <tr>
                <th>{tr(lang, 'thCase')}</th>
                <th>{tr(lang, 'thScope')}</th>
                <th>{tr(lang, 'thSource')}</th>
                <th>{tr(lang, 'thStatus')}</th>
                <th>{tr(lang, 'thLatency')}</th>
                <th>{tr(lang, 'thSteps')}</th>
                <th>{tr(lang, 'thTokens')}</th>
              </tr>
            </thead>
            <tbody>
              {results.map((r) => (
                <tr key={r.id} onClick={() => onInspectTrace(r)}>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
                      <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)', width: 42 }}>
                        {r.case_id}
                      </span>
                      <span style={{ fontWeight: 500 }}>{r.case_title}</span>
                      {(r.outcome_checks?.length ?? 0) > 0 && (
                        <span className="chip chip-indigo mono" style={{ fontSize: 10 }}>
                          Sandbox
                        </span>
                      )}
                    </div>
                  </td>
                  <td>
                    <span className="chip">{r.dimension}</span>
                  </td>
                  <td>
                    <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                      {r.dataset_id}
                    </span>
                  </td>
                  <td>
                    <span className={`chip ${r.passed ? 'chip-jade' : 'chip-rose'}`}>
                      <span className="dot" style={{ background: r.passed ? 'var(--jade)' : 'var(--rose)' }} />
                      {r.passed ? passText : failText}
                    </span>
                  </td>
                  <td className="mono">{(Number(r.latency_ms) / 1000).toFixed(2)}s</td>
                  <td className="mono">{r.steps}</td>
                  <td className="mono">{r.total_tokens}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
