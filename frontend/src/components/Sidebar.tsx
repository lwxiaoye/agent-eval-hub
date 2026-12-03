import { useEffect, useState } from 'react';
import { PROTO_LABELS, tr } from '../i18n';
import type { AgentItem, LangMode, ViewKey } from '../types';
import { AgentsIcon, BrandMark, CompareIcon, DatasetsIcon, OverviewIcon, TracesIcon } from './Icons';

interface SidebarProps {
  lang: LangMode;
  view: ViewKey;
  agents: AgentItem[];
  activeAgent: AgentItem | null;
  datasetCount: number;
  failCount: number;
  dbDialect: string;
  mobileOpen: boolean;
  onSelectAgent: (id: string) => void;
  onSelectView: (v: ViewKey) => void;
  onConnectNew: () => void;
}

export function Sidebar({
  lang,
  view,
  agents,
  activeAgent,
  datasetCount,
  failCount,
  dbDialect,
  mobileOpen,
  onSelectAgent,
  onSelectView,
  onConnectNew,
}: SidebarProps) {
  const [popoverOpen, setPopoverOpen] = useState(false);

  useEffect(() => {
    const close = () => setPopoverOpen(false);
    document.addEventListener('click', close);
    return () => document.removeEventListener('click', close);
  }, []);

  return (
    <aside className={`sidebar ${mobileOpen ? 'is-mobile-open' : ''}`}>
      <div className="brand-bar">
        <div className="brand-mark">
          <BrandMark />
        </div>
        <div>
          <div className="brand-title">{tr(lang, 'brandTitle')}</div>
          <div className="brand-sub mono">{tr(lang, 'brandSub')}</div>
        </div>
      </div>

      <div className="agent-picker-wrap">
        <div className="agent-picker-label">
          <span>{tr(lang, 'activeAgentLabel')}</span>
          <span className="mono">{agents.length} Agents</span>
        </div>

        <button
          type="button"
          className={`agent-trigger ${popoverOpen ? 'is-open' : ''}`}
          onClick={(e) => {
            e.stopPropagation();
            setPopoverOpen((v) => !v);
          }}
        >
          <div className="agent-avatar mono">{activeAgent?.avatar ?? '--'}</div>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ fontSize: 13, fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {activeAgent?.name ?? 'Loading...'}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 2 }}>
              <span className="dot" style={{ background: 'var(--jade)' }} />
              <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                {activeAgent ? PROTO_LABELS[activeAgent.protocol][lang] : '-'}
              </span>
            </div>
          </div>
          <svg className="chevron" width="14" height="14" viewBox="0 0 16 16" fill="none">
            <path d="M4 6.2L8 10.2L12 6.2" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>

        <div className={`agent-popover ${popoverOpen ? 'is-open' : ''}`} onClick={(e) => e.stopPropagation()}>
          <div style={{ padding: '5px 8px 6px', fontSize: 10.5, fontWeight: 600, color: 'var(--ink-muted)', letterSpacing: '0.06em', textTransform: 'uppercase' }}>
            {tr(lang, 'switchAgentHint')}
          </div>
          {agents.map((a) => {
            const isSel = a.id === activeAgent?.id;
            const rate = a.latest_run?.summary ? a.latest_run.summary.pass_rate : null;
            return (
              <button
                key={a.id}
                type="button"
                className={`agent-option ${isSel ? 'is-selected' : ''}`}
                onClick={() => {
                  setPopoverOpen(false);
                  onSelectAgent(a.id);
                }}
              >
                <div
                  className="agent-avatar mono"
                  style={{
                    width: 28,
                    height: 28,
                    fontSize: 11,
                    ...(isSel ? { background: 'var(--accent-ink)', color: 'var(--accent-ink-fg)', borderColor: 'transparent' } : {}),
                  }}
                >
                  {a.avatar}
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                    <span style={{ fontSize: 12.5, fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                      {a.name}
                    </span>
                    {isSel && (
                      <svg width="13" height="13" viewBox="0 0 16 16" fill="none">
                        <path d="M3.5 8.2L6.6 11.3L12.5 5.2" stroke="var(--jade)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                    )}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 3, fontSize: 11, color: 'var(--ink-muted)' }}>
                    <span className="mono">{PROTO_LABELS[a.protocol][lang]}</span>
                    <span>·</span>
                    <span>
                      {a.bound_dataset_count} {lang === 'zh' ? '套集' : 'suites'}
                    </span>
                    <span
                      className="mono"
                      style={{
                        marginLeft: 'auto',
                        color: rate === null ? 'var(--ink-muted)' : rate >= 90 ? 'var(--jade)' : 'var(--rose)',
                        fontWeight: 600,
                      }}
                    >
                      {rate === null ? (lang === 'zh' ? '新接入' : 'NEW') : `${rate}%`}
                    </span>
                  </div>
                </div>
              </button>
            );
          })}
          <div className="agent-option-divider" />
          <button
            type="button"
            className="agent-add-btn"
            onClick={() => {
              setPopoverOpen(false);
              onConnectNew();
            }}
          >
            <span>+</span>
            <span>{tr(lang, 'connectNewAgent')}</span>
          </button>
        </div>
      </div>

      <nav className="nav-list">
        <button type="button" className={`nav-btn ico-hit ${view === 'overview' ? 'is-active' : ''}`} onClick={() => onSelectView('overview')}>
          <OverviewIcon />
          <span>{tr(lang, 'navOverview')}</span>
        </button>
        <button type="button" className={`nav-btn ico-hit ${view === 'datasets' ? 'is-active' : ''}`} onClick={() => onSelectView('datasets')}>
          <DatasetsIcon />
          <span>{tr(lang, 'navDatasets')}</span>
          <span className="nav-count mono">{datasetCount}</span>
        </button>
        <button type="button" className={`nav-btn ico-hit ${view === 'compare' ? 'is-active' : ''}`} onClick={() => onSelectView('compare')}>
          <CompareIcon />
          <span>{tr(lang, 'navCompare')}</span>
        </button>
        <button type="button" className={`nav-btn ico-hit ${view === 'traces' ? 'is-active' : ''}`} onClick={() => onSelectView('traces')}>
          <TracesIcon />
          <span>{tr(lang, 'navTraces')}</span>
          <span className="nav-count mono" style={{ color: failCount > 0 ? 'var(--rose)' : 'var(--jade)' }}>
            {failCount}
          </span>
        </button>
        <button type="button" className={`nav-btn ico-hit ${view === 'review' ? 'is-active' : ''}`} onClick={() => onSelectView('review')}>
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <rect x="2.2" y="2.2" width="11.6" height="11.6" rx="2.6" stroke="currentColor" strokeWidth="1.4" />
            <path d="M5.2 8.2L7.2 10.2L11 6.2" stroke="var(--slate-indigo)" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span>{tr(lang, 'navReview')}</span>
        </button>
        <button type="button" className={`nav-btn ico-hit ${view === 'targets' ? 'is-active' : ''}`} onClick={() => onSelectView('targets')}>
          <AgentsIcon />
          <span>{tr(lang, 'navTargets')}</span>
        </button>
      </nav>

      <div className="sidebar-foot">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 5 }}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 500, color: 'var(--ink-secondary)' }}>
            <span className="live-dot" style={{ color: 'var(--jade)' }} />
            <span>{dbDialect.toUpperCase()}</span>
          </span>
          <span className="mono" style={{ fontSize: 10.5 }}>
            JSONB · Live
          </span>
        </div>
        <div className="mono" style={{ fontSize: 10.5, opacity: 0.8 }}>
          React + FastAPI · Dry-Run Safe
        </div>
      </div>
    </aside>
  );
}
