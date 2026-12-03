import { Fragment, useEffect, useState } from 'react';
import { tr } from '../i18n';
import type { AgentItem, EvalRunInfo, LangMode, RunDiffResponse } from '../types';

interface CompareViewProps {
  lang: LangMode;
  diff: RunDiffResponse | null;
  runs: EvalRunInfo[];
  agents: AgentItem[];
  onCompareRuns: (baselineId: string, currentId: string) => void;
}

export function CompareView({ lang, diff, runs, agents, onCompareRuns }: CompareViewProps) {
  const completedRuns = runs.filter((r) => r.status === 'completed');
  const [baselineId, setBaselineId] = useState(diff?.baseline_run_id || '');
  const [currentId, setCurrentId] = useState(diff?.current_run_id || '');
  const [expandedCaseId, setExpandedCaseId] = useState<string | null>(null);

  useEffect(() => {
    if (diff) {
      setBaselineId(diff.baseline_run_id);
      setCurrentId(diff.current_run_id);
    } else if (completedRuns.length >= 2) {
      setCurrentId((prev) => prev || completedRuns[0].id);
      setBaselineId((prev) => prev || completedRuns[1].id);
    }
  }, [diff, completedRuns]);

  const agentNameMap = new Map(agents.map((a) => [a.id, a.short_name]));
  const formatRunOption = (r: EvalRunInfo) => {
    const aName = agentNameMap.get(r.agent_id) || r.agent_id;
    return `${aName} · ${r.label} (${r.id}) · ${r.summary.pass_rate}%`;
  };

  const passText = lang === 'zh' ? '通过' : 'PASS';
  const failText = lang === 'zh' ? '未通过' : 'FAIL';
  const deltaMap: Record<string, string> =
    lang === 'zh'
      ? { fixed: '修复提升', regression: '发生回归', stable_pass: '稳定通过', still_fail: '持续待修', new: '新增用例' }
      : { fixed: 'FIXED', regression: 'REGRESSION', stable_pass: 'STABLE PASS', still_fail: 'STILL FAIL', new: 'NEW' };

  return (
    <>
      <div className="card anim-in" style={{ padding: '20px 24px', marginBottom: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 15.5, fontWeight: 650 }}>{tr(lang, 'compareTitle')}</h2>
            <div style={{ fontSize: 12.5, color: 'var(--ink-muted)', marginTop: 3 }}>
              {lang === 'zh'
                ? '自由选择任意两次历史评测（支持跨 Agent 横评），点击任意行展开回答与归因对比。'
                : 'Select any two completed runs (including cross-Agent) and click a row to inspect answer diffs.'}
            </div>
          </div>
          {diff && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className={`chip ${diff.pass_rate_delta >= 0 ? 'chip-jade' : 'chip-rose'} mono`}>
                {lang === 'zh' ? '通过率' : 'Pass'} {diff.pass_rate_delta >= 0 ? '+' : ''}
                {diff.pass_rate_delta}%
              </span>
              <span className="chip chip-jade mono">
                {lang === 'zh' ? '修复' : 'Fixed'} {diff.fixed_count}
              </span>
              <span className={`chip ${diff.regression_count > 0 ? 'chip-rose' : ''} mono`}>
                {lang === 'zh' ? '回归' : 'Regressed'} {diff.regression_count}
              </span>
              {diff.total_cost_delta_usd != null && (
                <span className="chip mono">
                  Cost Δ {diff.total_cost_delta_usd >= 0 ? '+' : '-'}${Math.abs(diff.total_cost_delta_usd).toFixed(4)}
                </span>
              )}
            </div>
          )}
        </div>

        {completedRuns.length >= 2 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 14, flexWrap: 'wrap' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--ink-secondary)' }}>
              <span>{tr(lang, 'baseline')}:</span>
              <select
                className="input"
                style={{ width: 'auto', minWidth: 240, padding: '6px 10px', fontSize: 12 }}
                value={baselineId}
                onChange={(e) => {
                  const nextBase = e.target.value;
                  setBaselineId(nextBase);
                  if (nextBase && currentId) onCompareRuns(nextBase, currentId);
                }}
              >
                {completedRuns.map((r) => (
                  <option key={r.id} value={r.id}>
                    {formatRunOption(r)}
                  </option>
                ))}
              </select>
            </label>
            <span style={{ color: 'var(--ink-muted)' }}>→</span>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--ink-secondary)' }}>
              <span>{tr(lang, 'current')}:</span>
              <select
                className="input"
                style={{ width: 'auto', minWidth: 240, padding: '6px 10px', fontSize: 12 }}
                value={currentId}
                onChange={(e) => {
                  const nextCur = e.target.value;
                  setCurrentId(nextCur);
                  if (baselineId && nextCur) onCompareRuns(baselineId, nextCur);
                }}
              >
                {completedRuns.map((r) => (
                  <option key={r.id} value={r.id}>
                    {formatRunOption(r)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
      </div>

      {!diff ? (
        <div className="card anim-in" style={{ padding: '40px 24px', textAlign: 'center', color: 'var(--ink-muted)' }}>
          {lang === 'zh'
            ? '至少需要 2 次已完成评测才可进行版本对比。请点击右上角「发起评测」或在上方选择对比版本。'
            : 'Run at least 2 evaluations to compare iterations.'}
        </div>
      ) : (
        <div className="card anim-in d1" style={{ overflowX: 'auto' }}>
          <table className="atelier-table">
            <thead>
              <tr>
                <th>{tr(lang, 'thCase')}</th>
                <th>{tr(lang, 'baseline')}</th>
                <th>{tr(lang, 'current')}</th>
                <th>{lang === 'zh' ? '变化' : 'Delta'}</th>
                <th>{lang === 'zh' ? '耗时变化' : 'Latency Δ'}</th>
                <th>{lang === 'zh' ? 'Token 变化' : 'Tokens Δ'}</th>
                <th>{lang === 'zh' ? '成本变化' : 'Cost Δ'}</th>
              </tr>
            </thead>
            <tbody>
              {diff.items.map((it) => {
                const cls = it.delta === 'fixed' ? 'chip-jade' : it.delta === 'regression' || it.delta === 'still_fail' ? 'chip-rose' : '';
                const isExpanded = expandedCaseId === it.case_id;
                return (
                  <Fragment key={it.case_id}>
                    <tr
                      style={{ cursor: 'pointer' }}
                      onClick={() => setExpandedCaseId(isExpanded ? null : it.case_id)}
                      title={lang === 'zh' ? '点击展开回答与诊断对比' : 'Click to inspect answer diff'}
                    >
                      <td>
                        <span className="mono" style={{ color: 'var(--ink-muted)', marginRight: 8 }}>
                          {isExpanded ? '▾' : '▸'} {it.case_id}
                        </span>
                        <strong>{it.case_title}</strong>
                      </td>
                      <td>
                        {it.baseline_passed === null ? (
                          <span className="chip">{lang === 'zh' ? '新增' : 'NEW'}</span>
                        ) : (
                          <span className={`chip ${it.baseline_passed ? 'chip-jade' : 'chip-rose'}`}>
                            {it.baseline_passed ? passText : failText}
                          </span>
                        )}
                      </td>
                      <td>
                        <span className={`chip ${it.current_passed ? 'chip-jade' : 'chip-rose'}`}>
                          {it.current_passed ? passText : failText}
                        </span>
                      </td>
                      <td>
                        <span className={`chip ${cls}`}>{deltaMap[it.delta] || it.delta}</span>
                      </td>
                      <td className="mono">
                        {it.latency_delta_ms >= 0 ? '+' : ''}
                        {it.latency_delta_ms}ms
                      </td>
                      <td className="mono">
                        {it.tokens_delta >= 0 ? '+' : ''}
                        {it.tokens_delta}
                      </td>
                      <td className="mono">
                        {(it.cost_delta_usd ?? 0) >= 0 ? '+' : '-'}${Math.abs(it.cost_delta_usd ?? 0).toFixed(4)}
                      </td>
                    </tr>
                    {isExpanded && (
                      <tr>
                        <td colSpan={7} style={{ background: 'var(--bg-subtle)', padding: '14px 18px' }}>
                          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14 }}>
                            <div style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-card)', border: '1px solid var(--border-soft)' }}>
                              <div style={{ fontSize: 11, fontWeight: 650, color: 'var(--ink-muted)', marginBottom: 6 }}>
                                {tr(lang, 'baseline')} ({diff.baseline_run_id})
                              </div>
                              {it.baseline_diagnosis && (
                                <div style={{ fontSize: 12, color: 'var(--ink-secondary)', marginBottom: 6 }}>
                                  <strong>{lang === 'zh' ? '归因：' : 'Diag: '}</strong>
                                  {it.baseline_diagnosis}
                                </div>
                              )}
                              <div style={{ fontSize: 12, color: 'var(--ink-secondary)', whiteSpace: 'pre-wrap', maxHeight: 160, overflowY: 'auto' }}>
                                {it.baseline_answer || (lang === 'zh' ? '（基线无此用例回答）' : '(No baseline answer)')}
                              </div>
                            </div>
                            <div style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-card)', border: '1px solid var(--border-soft)' }}>
                              <div style={{ fontSize: 11, fontWeight: 650, color: 'var(--slate-indigo)', marginBottom: 6 }}>
                                {tr(lang, 'current')} ({diff.current_run_id})
                              </div>
                              {it.current_diagnosis && (
                                <div style={{ fontSize: 12, color: 'var(--ink-secondary)', marginBottom: 6 }}>
                                  <strong>{lang === 'zh' ? '归因：' : 'Diag: '}</strong>
                                  {it.current_diagnosis}
                                </div>
                              )}
                              <div style={{ fontSize: 12, color: 'var(--ink-secondary)', whiteSpace: 'pre-wrap', maxHeight: 160, overflowY: 'auto' }}>
                                {it.current_answer || (lang === 'zh' ? '（无回答内容）' : '(No answer)')}
                              </div>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
