import { useState } from 'react';
import { tr } from '../i18n';
import type { AgentItem, DatasetInfo, LangMode } from '../types';

interface DatasetsViewProps {
  lang: LangMode;
  activeAgent: AgentItem | null;
  datasets: DatasetInfo[];
  onOpenImport: (tab: 'upload' | 'system' | 'ai') => void;
  onInspectSuite: (ds: DatasetInfo) => void;
  onBindSuite: (datasetId: string) => void;
  onRunSuite: (datasetId: string) => void;
  onCloneSuite?: (ds: DatasetInfo) => void;
  onDeleteSuite?: (ds: DatasetInfo) => void;
}

export function DatasetsView({
  lang,
  activeAgent,
  datasets,
  onOpenImport,
  onInspectSuite,
  onBindSuite,
  onRunSuite,
  onCloneSuite,
  onDeleteSuite,
}: DatasetsViewProps) {
  const [filter, setFilter] = useState<'all' | 'system' | 'custom' | 'bound'>('all');

  const filtered = datasets.filter((d) => {
    if (filter === 'system') return d.origin === 'system';
    if (filter === 'custom') return d.origin === 'custom';
    if (filter === 'bound') return Boolean(activeAgent && d.bound_agent_ids.includes(activeAgent.id));
    return true;
  });

  const sysCount = datasets.filter((d) => d.origin === 'system').length;
  const custCount = datasets.filter((d) => d.origin === 'custom').length;
  const boundCount = activeAgent ? datasets.filter((d) => d.bound_agent_ids.includes(activeAgent.id)).length : 0;

  return (
    <>
      <div className="card anim-in" style={{ padding: '20px 24px', display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
        <div style={{ maxWidth: 660 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <h2 style={{ margin: 0, fontSize: 16, fontWeight: 650 }}>{tr(lang, 'dsHeroTitle')}</h2>
            {activeAgent && <span className="chip chip-indigo mono">{activeAgent.short_name}</span>}
          </div>
          <p style={{ margin: '5px 0 0', fontSize: 12.5, color: 'var(--ink-secondary)' }}>{tr(lang, 'dsHeroSub')}</p>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="btn-ghost" onClick={() => onOpenImport('system')}>
            {tr(lang, 'impTabSystem')}
          </button>
          <button type="button" className="btn-primary" onClick={() => onOpenImport('upload')}>
            + {tr(lang, 'btnImportQuick')}
          </button>
        </div>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, margin: '16px 0' }}>
        <div className="seg" style={{ overflowX: 'auto', maxWidth: '100%' }}>
          <button type="button" className={`seg-btn ${filter === 'all' ? 'is-active' : ''}`} onClick={() => setFilter('all')}>
            {tr(lang, 'fAll')} ({datasets.length})
          </button>
          <button type="button" className={`seg-btn ${filter === 'system' ? 'is-active' : ''}`} onClick={() => setFilter('system')}>
            {tr(lang, 'fSystem')} ({sysCount})
          </button>
          <button type="button" className={`seg-btn ${filter === 'custom' ? 'is-active' : ''}`} onClick={() => setFilter('custom')}>
            {tr(lang, 'fCustom')} ({custCount})
          </button>
          <button type="button" className={`seg-btn ${filter === 'bound' ? 'is-active' : ''}`} onClick={() => setFilter('bound')}>
            {tr(lang, 'fBound')} ({boundCount})
          </button>
        </div>
        <div className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
          PostgreSQL JSONB · JSON / JSONL / CSV
        </div>
      </div>

      <div className="grid-2">
        {filtered.map((ds, i) => {
          const isSys = ds.origin === 'system';
          const isBound = Boolean(activeAgent && ds.bound_agent_ids.includes(activeAgent.id));
          const hasSandbox = (ds.cases || []).some((c) => Boolean(c.environment) || (c.outcome_verifiers?.length ?? 0) > 0);
          return (
            <div key={ds.id} className={`card anim-in d${(i % 4) + 1}`} style={{ padding: '20px 22px', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: 14 }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                    <span className={`chip ${isSys ? 'chip-indigo' : 'chip-jade'}`}>
                      {isSys ? tr(lang, 'badgeSystem') : tr(lang, 'badgeCustom')}
                    </span>
                    {hasSandbox && (
                      <span className="chip chip-teal mono" style={{ fontSize: 10.5 }}>
                        Sandbox
                      </span>
                    )}
                    {isBound && <span className="chip chip-teal">{lang === 'zh' ? '已绑定当前 Agent' : 'Bound'}</span>}
                  </div>
                  <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                    {ds.case_count} {lang === 'zh' ? '题' : ds.case_count === 1 ? 'case' : 'cases'} · {ds.version}
                  </span>
                </div>

                <h3 style={{ margin: '10px 0 4px', fontSize: 15, fontWeight: 650 }}>{ds.name}</h3>
                <p style={{ margin: 0, fontSize: 12.5, color: 'var(--ink-secondary)', lineHeight: 1.55 }}>{ds.description}</p>

                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 12 }}>
                  {(ds.tags || []).map((tg) => (
                    <span key={tg} className="chip mono" style={{ fontSize: 11 }}>
                      {tg}
                    </span>
                  ))}
                </div>

                <div style={{ marginTop: 12, padding: '10px 12px', borderRadius: 10, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)' }}>
                  <div style={{ fontSize: 10.5, fontWeight: 600, color: 'var(--ink-muted)', textTransform: 'uppercase', letterSpacing: '0.06em', marginBottom: 6 }}>
                    {lang === 'zh' ? '题目预览（点击下方查看全部）' : 'Sample Cases'}
                  </div>
                  {(ds.cases || []).slice(0, 2).map((c) => (
                    <div key={c.id} style={{ display: 'flex', alignItems: 'baseline', gap: 8, fontSize: 12, padding: '3px 0', color: 'var(--ink-secondary)' }}>
                      <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)', flexShrink: 0 }}>
                        {c.id}
                      </span>
                      <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', flex: 1 }}>{c.prompt}</span>
                      <span className="mono" style={{ fontSize: 10.5, color: 'var(--slate-indigo)', flexShrink: 0 }}>
                        {c.gate_label}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, paddingTop: 10, borderTop: '1px solid var(--border-soft)', flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <button type="button" className="btn-ghost" style={{ fontSize: 12, padding: '6px 11px' }} onClick={() => onInspectSuite(ds)}>
                    {tr(lang, 'viewCases')} ({ds.case_count})
                  </button>
                  {onCloneSuite && (
                    <button type="button" className="btn-ghost" style={{ fontSize: 12, padding: '6px 9px' }} onClick={() => onCloneSuite(ds)}>
                      {lang === 'zh' ? '克隆' : 'Clone'}
                    </button>
                  )}
                  {!isSys && onDeleteSuite && (
                    <button type="button" className="btn-ghost" style={{ fontSize: 12, padding: '6px 9px', color: 'var(--rose)' }} onClick={() => onDeleteSuite(ds)}>
                      {lang === 'zh' ? '删除' : 'Del'}
                    </button>
                  )}
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                  {activeAgent && !isBound && (
                    <button type="button" className="btn-ghost" style={{ fontSize: 12, padding: '6px 11px', color: 'var(--slate-indigo)' }} onClick={() => onBindSuite(ds.id)}>
                      + {tr(lang, 'cloneToAgent')}
                    </button>
                  )}
                  <button type="button" className="btn-primary" style={{ fontSize: 12, padding: '6px 12px' }} onClick={() => onRunSuite(ds.id)}>
                    {tr(lang, 'runThisSuite')}
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}
