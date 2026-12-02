import { tr } from '../i18n';
import type { LangMode, RunDiffResponse } from '../types';

export function CompareView({ lang, diff }: { lang: LangMode; diff: RunDiffResponse | null }) {
  if (!diff) {
    return (
      <div className="card anim-in" style={{ padding: '40px 24px', textAlign: 'center', color: 'var(--ink-muted)' }}>
        {lang === 'zh'
          ? '当前 Agent 至少需要 2 次已完成评测才可进行版本对比。请点击右上角「发起评测」。'
          : 'Run at least 2 evaluations on this Agent to compare iterations.'}
      </div>
    );
  }

  const passText = lang === 'zh' ? '通过' : 'PASS';
  const failText = lang === 'zh' ? '未通过' : 'FAIL';
  const deltaMap: Record<string, string> =
    lang === 'zh'
      ? { fixed: '修复提升', regression: '发生回归', stable_pass: '稳定通过', still_fail: '持续待修', new: '新增用例' }
      : { fixed: 'FIXED', regression: 'REGRESSION', stable_pass: 'STABLE PASS', still_fail: 'STILL FAIL', new: 'NEW' };

  return (
    <>
      <div className="card anim-in" style={{ padding: '20px 24px', marginBottom: 16, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 15.5, fontWeight: 650 }}>{tr(lang, 'compareTitle')}</h2>
          <div style={{ fontSize: 12.5, color: 'var(--ink-muted)', marginTop: 3 }}>{tr(lang, 'compareSub')}</div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span className="chip mono">{diff.baseline_run_id}</span>
          <span style={{ color: 'var(--ink-muted)' }}>→</span>
          <span className="chip chip-indigo mono">{diff.current_run_id}</span>
          <span className={`chip ${diff.pass_rate_delta >= 0 ? 'chip-jade' : 'chip-rose'} mono`}>
            {diff.pass_rate_delta >= 0 ? '+' : ''}
            {diff.pass_rate_delta}%
          </span>
        </div>
      </div>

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
            </tr>
          </thead>
          <tbody>
            {diff.items.map((it) => {
              const cls = it.delta === 'fixed' ? 'chip-jade' : it.delta === 'regression' || it.delta === 'still_fail' ? 'chip-rose' : '';
              return (
                <tr key={it.case_id}>
                  <td>
                    <span className="mono" style={{ color: 'var(--ink-muted)', marginRight: 8 }}>
                      {it.case_id}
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
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
