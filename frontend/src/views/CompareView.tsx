import { Fragment, useEffect, useState } from 'react';
import { evalApi } from '../api';
import { tr } from '../i18n';
import type { AgentItem, EvalRunInfo, LangMode, MatrixCompareResponse, PairwiseCompareResponse, RunDiffResponse, ToastKind } from '../types';

interface CompareViewProps {
  lang: LangMode;
  diff: RunDiffResponse | null;
  runs: EvalRunInfo[];
  agents: AgentItem[];
  onCompareRuns: (baselineId: string, currentId: string) => void;
  onToast: (msg: string, kind?: ToastKind) => void;
}

export function CompareView({ lang, diff, runs, agents, onCompareRuns, onToast }: CompareViewProps) {
  const completedRuns = runs.filter((r) => r.status === 'completed');
  const [baselineId, setBaselineId] = useState(diff?.baseline_run_id || '');
  const [currentId, setCurrentId] = useState(diff?.current_run_id || '');
  const [mode, setMode] = useState<'pair' | 'matrix'>('pair');
  const [matrixIds, setMatrixIds] = useState<string[]>(() => completedRuns.slice(0, 3).map((r) => r.id));
  const [matrixData, setMatrixData] = useState<MatrixCompareResponse | null>(null);
  const [loadingMatrix, setLoadingMatrix] = useState(false);
  const [expandedCaseId, setExpandedCaseId] = useState<string | null>(null);
  const [pairwise, setPairwise] = useState<PairwiseCompareResponse | null>(null);
  const [runningPairwise, setRunningPairwise] = useState(false);

  const loadMatrix = async (ids: string[]) => {
    if (ids.length < 2) return;
    setLoadingMatrix(true);
    try {
      setMatrixData(await evalApi.matrixCompareRuns(ids));
    } catch (e) {
      onToast((e as Error).message, 'error');
    } finally {
      setLoadingMatrix(false);
    }
  };

  useEffect(() => {
    if (mode === 'matrix' && matrixIds.length >= 2) {
      void loadMatrix(matrixIds);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, matrixIds.join(',')]);

  useEffect(() => {
    setPairwise(null);
    if (diff) {
      setBaselineId(diff.baseline_run_id);
      setCurrentId(diff.current_run_id);
    } else if (completedRuns.length >= 2) {
      setCurrentId((prev) => prev || completedRuns[0].id);
      setBaselineId((prev) => prev || completedRuns[1].id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [diff?.baseline_run_id, diff?.current_run_id, runs.length]);

  const handleRunPairwise = async () => {
    if (!baselineId || !currentId) return;
    setRunningPairwise(true);
    try {
      const res = await evalApi.pairwiseCompareRuns(currentId, baselineId);
      setPairwise(res);
      onToast(
        lang === 'zh'
          ? `盲测完成：当前胜出 ${res.b_wins} · 基线胜出 ${res.a_wins} · 平局 ${res.ties}`
          : `Pairwise done: B wins ${res.b_wins}, A wins ${res.a_wins}, Ties ${res.ties}`,
        'success',
      );
    } catch (e) {
      onToast((e as Error).message, 'error');
    } finally {
      setRunningPairwise(false);
    }
  };

  const pairwiseMap = new Map(
    (pairwise?.items || []).map((x) => [x.case_key || `${x.dataset_id || ''}:${x.case_id}`, x]),
  );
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
            <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>{tr(lang, 'compareTitle')}</h2>
            <div style={{ fontSize: 12.5, color: 'var(--ink-muted)', marginTop: 3 }}>
              {lang === 'zh'
                ? '自由选择任意两次历史评测（支持跨 Agent 横评），支持 AI 盲测胜率对比，点击行展开回答 Diff。'
                : 'Select any two runs for side-by-side diff or AI Pairwise blind win-rate comparison.'}
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div className="seg">
              <button type="button" className={`seg-btn ${mode === 'pair' ? 'is-active' : ''}`} onClick={() => setMode('pair')}>
                {lang === 'zh' ? '双版本 Diff' : 'A vs B Diff'}
              </button>
              <button type="button" className={`seg-btn ${mode === 'matrix' ? 'is-active' : ''}`} onClick={() => setMode('matrix')}>
                {lang === 'zh' ? '多模型矩阵 (2-5)' : 'Multi-Run Matrix'}
              </button>
            </div>
            {mode === 'pair' && diff && (
              <>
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
                {diff.mcnemar_p_value != null && (
                  <span
                    className={`chip ${diff.statistically_significant ? 'chip-indigo' : ''} mono`}
                    title={lang === 'zh' ? '配对 McNemar 精确检验 p 值 (<0.05 具统计显著性)' : 'Exact McNemar p-value (<0.05 significant)'}
                  >
                    p={diff.mcnemar_p_value.toFixed(3)}{diff.statistically_significant ? ' ★' : ''}
                  </span>
                )}
                {diff.total_cost_delta_usd != null && (
                  <span className="chip mono">
                    Cost Δ {diff.total_cost_delta_usd >= 0 ? '+' : '-'}${Math.abs(diff.total_cost_delta_usd).toFixed(4)}
                  </span>
                )}
                <button
                  type="button"
                  className="btn-primary"
                  style={{ padding: '6px 13px', fontSize: 12 }}
                  disabled={runningPairwise || !baselineId || !currentId}
                  onClick={() => void handleRunPairwise()}
                >
                  {runningPairwise
                    ? lang === 'zh'
                      ? 'AI 盲测裁决中...'
                      : 'Running Pairwise...'
                    : lang === 'zh'
                      ? 'AI 盲测胜率 (A vs B)'
                      : 'Run Pairwise A vs B'}
                </button>
              </>
            )}
          </div>
        </div>

        {mode === 'matrix' && completedRuns.length >= 2 && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7, marginTop: 14 }}>
            {completedRuns.slice(0, 10).map((r) => {
              const on = matrixIds.includes(r.id);
              return (
                <button
                  key={r.id}
                  type="button"
                  className={on ? 'chip chip-indigo' : 'chip'}
                  style={{ cursor: 'pointer', border: on ? '1px solid var(--slate-indigo)' : '1px solid var(--border-soft)', padding: '5px 10px' }}
                  onClick={() => {
                    setMatrixIds((prev) =>
                      prev.includes(r.id) ? prev.filter((x) => x !== r.id) : prev.length < 5 ? [...prev, r.id] : prev,
                    );
                  }}
                >
                  {on ? '✓ ' : '+ '}
                  {agentNameMap.get(r.agent_id) || r.agent_id} · {r.label} ({r.summary.pass_rate}%)
                </button>
              );
            })}
          </div>
        )}

        {mode === 'pair' && completedRuns.length >= 2 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 14, flexWrap: 'wrap' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--ink-secondary)' }}>
              <span>{tr(lang, 'baseline')} (A):</span>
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
              <span>{tr(lang, 'current')} (B):</span>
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
        {mode === 'pair' && diff?.sample_size_warning && (
          <div style={{ marginTop: 12, padding: '8px 12px', borderRadius: 10, background: 'var(--bg-subtle)', border: '1px solid var(--border-strong)', color: 'var(--ink-secondary)', fontSize: 12 }}>
            ⚠ {diff.sample_size_warning}
          </div>
        )}
      </div>

      {pairwise && (
        <div className="card anim-in" style={{ padding: '16px 22px', marginBottom: 16, borderTop: '2px solid var(--slate-indigo)' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', marginBottom: 10 }}>
            <div style={{ fontSize: 13.5, fontWeight: 650 }}>
              {lang === 'zh' ? 'Pairwise 盲测胜率结果（当前 B vs 基线 A）' : 'Pairwise Blind Win-Rate (Current B vs Baseline A)'}
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <span className="chip chip-jade mono">
                {lang === 'zh' ? '当前 B 胜出' : 'B Wins'}: {pairwise.b_wins} ({pairwise.b_win_rate}%)
              </span>
              <span className="chip chip-rose mono">
                {lang === 'zh' ? '基线 A 胜出' : 'A Wins'}: {pairwise.a_wins}
              </span>
              <span className="chip mono">
                {lang === 'zh' ? '平局' : 'Ties'}: {pairwise.ties}
              </span>
              {pairwise.p_value != null && (
                <span className={`chip ${pairwise.statistically_significant ? 'chip-indigo' : ''} mono`}>
                  p={pairwise.p_value.toFixed(3)}{pairwise.statistically_significant ? ' ★' : ''}
                </span>
              )}
              {(pairwise.position_bias_count ?? 0) > 0 && (
                <span className="chip mono" title={lang === 'zh' ? 'A/B 顺序互换后裁判结论不一致的样本已自动判平以消除位置偏见' : 'Position-swapped conflicts forced to Tie'}>
                  {lang === 'zh' ? `位置偏见纠偏 ${pairwise.position_bias_count}` : `Debiased ${pairwise.position_bias_count}`}
                </span>
              )}
            </div>
          </div>
          <div style={{ display: 'flex', height: 8, borderRadius: 999, overflow: 'hidden', background: 'var(--bg-subtle)' }}>
            {pairwise.total_compared > 0 && (
              <>
                <div style={{ width: `${(pairwise.b_wins / pairwise.total_compared) * 100}%`, background: 'var(--jade)' }} />
                <div style={{ width: `${(pairwise.ties / pairwise.total_compared) * 100}%`, background: 'var(--stone-bar)' }} />
                <div style={{ width: `${(pairwise.a_wins / pairwise.total_compared) * 100}%`, background: 'var(--rose)' }} />
              </>
            )}
          </div>
        </div>
      )}

      {mode === 'matrix' ? (
        loadingMatrix ? (
          <div className="card" style={{ padding: 36, textAlign: 'center', color: 'var(--ink-muted)' }}>
            {lang === 'zh' ? '正在计算多模型横评矩阵...' : 'Computing matrix...'}
          </div>
        ) : !matrixData || matrixData.columns.length < 2 ? (
          <div className="card" style={{ padding: 36, textAlign: 'center', color: 'var(--ink-muted)' }}>
            {lang === 'zh' ? '请在上方勾选 2~5 次已完成评测进行同屏矩阵对比。' : 'Select 2-5 completed runs above.'}
          </div>
        ) : (
          <div className="card anim-in" style={{ overflowX: 'auto' }}>
            <table className="atelier-table">
              <thead>
                <tr>
                  <th>{tr(lang, 'thCase')}</th>
                  {matrixData.columns.map((col) => (
                    <th key={col.run_id}>
                      <div>{agentNameMap.get(col.agent_id) || col.agent_id}</div>
                      <div className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)', fontWeight: 500 }}>
                        {col.label} · {col.pass_rate}% · ${col.total_cost_usd.toFixed(4)}
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {matrixData.rows.map((row) => {
                  const rowKey = row.case_key || `${row.dataset_id || ''}:${row.case_id}`;
                  return (
                  <tr key={rowKey}>
                    <td>
                      <span className="mono" style={{ color: 'var(--ink-muted)', marginRight: 8 }}>
                        {row.dataset_id ? `${row.dataset_id}:` : ''}{row.case_id}
                      </span>
                      <strong>{row.case_title}</strong>
                    </td>
                    {matrixData.columns.map((col) => {
                      const cell = row.cells[col.run_id];
                      return (
                        <td key={col.run_id}>
                          {cell ? (
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                              <span className={`chip ${cell.passed ? 'chip-jade' : 'chip-rose'}`}>
                                {cell.passed ? passText : failText}
                              </span>
                              <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                                {(cell.latency_ms / 1000).toFixed(2)}s
                              </span>
                            </div>
                          ) : (
                            <span style={{ color: 'var(--ink-muted)' }}>—</span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )
      ) : !diff ? (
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
                <th>{tr(lang, 'baseline')} (A)</th>
                <th>{tr(lang, 'current')} (B)</th>
                <th>{lang === 'zh' ? '变化' : 'Delta'}</th>
                {pairwise && <th>{lang === 'zh' ? '盲测胜者' : 'Pairwise'}</th>}
                <th>{lang === 'zh' ? '耗时变化' : 'Latency Δ'}</th>
                <th>{lang === 'zh' ? 'Token 变化' : 'Tokens Δ'}</th>
                <th>{lang === 'zh' ? '成本变化' : 'Cost Δ'}</th>
              </tr>
            </thead>
            <tbody>
              {diff.items.map((it) => {
                const rowKey = it.case_key || `${it.dataset_id || ''}:${it.case_id}`;
                const cls = it.delta === 'fixed' ? 'chip-jade' : it.delta === 'regression' || it.delta === 'still_fail' ? 'chip-rose' : '';
                const isExpanded = expandedCaseId === rowKey;
                const pw = pairwiseMap.get(rowKey) || pairwiseMap.get(it.case_id);
                return (
                  <Fragment key={rowKey}>
                    <tr
                      style={{ cursor: 'pointer' }}
                      onClick={() => setExpandedCaseId(isExpanded ? null : rowKey)}
                      title={lang === 'zh' ? '点击展开回答与诊断对比' : 'Click to inspect answer diff'}
                    >
                      <td>
                        <span className="mono" style={{ color: 'var(--ink-muted)', marginRight: 8 }}>
                          {isExpanded ? '▾' : '▸'} {it.dataset_id ? `${it.dataset_id}:` : ''}{it.case_id}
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
                      {pairwise && (
                        <td>
                          {pw ? (
                            <span className={`chip ${pw.winner === 'B' ? 'chip-jade' : pw.winner === 'A' ? 'chip-rose' : ''}`} title={pw.reason}>
                              {pw.winner === 'B' ? (lang === 'zh' ? '当前 B 胜' : 'B Wins') : pw.winner === 'A' ? (lang === 'zh' ? '基线 A 胜' : 'A Wins') : lang === 'zh' ? '平局' : 'Tie'}
                            </span>
                          ) : (
                            '—'
                          )}
                        </td>
                      )}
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
                        <td colSpan={pairwise ? 8 : 7} style={{ background: 'var(--bg-subtle)', padding: '14px 18px' }}>
                          {pw && (
                            <div style={{ marginBottom: 10, fontSize: 12, color: 'var(--slate-indigo)', fontWeight: 500 }}>
                              {lang === 'zh' ? 'AI 盲测裁决理由：' : 'Pairwise Reason: '}
                              {pw.reason}
                            </div>
                          )}
                          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14 }}>
                            <div style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-card)', border: '1px solid var(--border-soft)' }}>
                              <div style={{ fontSize: 11, fontWeight: 650, color: 'var(--ink-muted)', marginBottom: 6 }}>
                                {tr(lang, 'baseline')} A ({diff.baseline_run_id})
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
                                {tr(lang, 'current')} B ({diff.current_run_id})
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
