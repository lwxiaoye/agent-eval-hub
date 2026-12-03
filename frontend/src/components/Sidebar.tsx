import { useEffect, useState } from 'react';
import { PROTO_LABELS, tr } from '../i18n';
import type { AgentItem, LangMode, ProjectInfo, ViewKey } from '../types';
import { AgentsIcon, BrandMark, CompareIcon, DatasetsIcon, OverviewIcon, ReviewIcon, TracesIcon } from './Icons';

interface SidebarProps {
  lang: LangMode;
  view: ViewKey;
  projects: ProjectInfo[];
  activeProjectId: string;
  agents: AgentItem[];
  activeAgent: AgentItem | null;
  datasetCount: number;
  failCount: number;
  dbDialect: string;
  mobileOpen: boolean;
  onSelectProject: (id: string) => void;
  onCreateProject: (name: string) => Promise<void>;
  onSelectAgent: (id: string) => void;
  onSelectView: (v: ViewKey) => void;
  onConnectNew: () => void;
}

export function Sidebar({
  lang,
  view,
  projects,
  activeProjectId,
  agents,
  activeAgent,
  datasetCount,
  failCount,
  dbDialect,
  mobileOpen,
  onSelectProject,
  onCreateProject,
  onSelectAgent,
  onSelectView,
  onConnectNew,
}: SidebarProps) {
  const [popoverOpen, setPopoverOpen] = useState(false);
  const [addingProj, setAddingProj] = useState(false);
  const [newProjName, setNewProjName] = useState('');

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

      {/* Lightweight Multi-Project Space Switcher */}
      <div style={{ padding: '0 14px 10px' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 4 }}>
          <span style={{ fontSize: 10.5, fontWeight: 600, color: 'var(--ink-muted)', letterSpacing: '0.05em', textTransform: 'uppercase' }}>
            {lang === 'zh' ? '项目空间' : 'Workspace'}
          </span>
          <button
            type="button"
            className="btn-ghost"
            style={{ padding: '1px 6px', fontSize: 11, height: 20, lineHeight: '16px' }}
            title={lang === 'zh' ? '新建项目空间' : 'New project workspace'}
            onClick={() => setAddingProj((v) => !v)}
          >
            {addingProj ? '×' : '+'}
          </button>
        </div>
        {addingProj ? (
          <div style={{ display: 'flex', gap: 4 }}>
            <input
              className="input"
              style={{ height: 28, fontSize: 12, padding: '2px 8px' }}
              placeholder={lang === 'zh' ? '项目名，如 客服组' : 'Project name'}
              value={newProjName}
              onChange={(e) => setNewProjName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && newProjName.trim()) {
                  void onCreateProject(newProjName.trim()).then(() => {
                    setNewProjName('');
                    setAddingProj(false);
                  });
                }
              }}
            />
            <button
              type="button"
              className="btn-primary"
              style={{ height: 28, padding: '0 9px', fontSize: 11.5 }}
              onClick={() => {
                if (!newProjName.trim()) return;
                void onCreateProject(newProjName.trim()).then(() => {
                  setNewProjName('');
                  setAddingProj(false);
                });
              }}
            >
              {lang === 'zh' ? '建' : 'Add'}
            </button>
          </div>
        ) : (
          <select
            className="input"
            aria-label="Project Workspace"
            style={{ height: 30, fontSize: 12, padding: '2px 8px', background: 'var(--bg-subtle)' }}
            value={activeProjectId}
            onChange={(e) => onSelectProject(e.target.value)}
          >
            {projects.length === 0 ? (
              <option value="default">{lang === 'zh' ? '默认工作区' : 'Default Workspace'}</option>
            ) : (
              projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))
            )}
          </select>
        )}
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
          <ReviewIcon />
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
