import { PROTO_LABELS, tr } from '../i18n';
import type { AgentItem, LangMode } from '../types';

interface AgentsViewProps {
  lang: LangMode;
  agents: AgentItem[];
  onOpenNew: () => void;
  onEditAgent: (a: AgentItem) => void;
  onTestConn: (a: AgentItem) => void;
  onEvaluateAgent: (id: string) => void;
}

export function AgentsView({ lang, agents, onOpenNew, onEditAgent, onTestConn, onEvaluateAgent }: AgentsViewProps) {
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
    </>
  );
}
