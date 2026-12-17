import { tr } from '../i18n';
import type { AgentItem, EvalRunInfo, LangMode, ThemeMode, UserRole, ViewKey } from '../types';

interface TopbarProps {
  lang: LangMode;
  theme: ThemeMode;
  view: ViewKey;
  activeAgent: AgentItem | null;
  activeRun: EvalRunInfo | null;
  authRequired?: boolean;
  userRole?: UserRole;
  onOpenAuth?: () => void;
  onToggleMobile: () => void;
  onSetTheme: (t: ThemeMode) => void;
  onSetLang: (l: LangMode) => void;
  onOpenImport: () => void;
  onOpenRun: () => void;
}

const VIEW_TITLE_KEY: Record<ViewKey, string> = {
  overview: 'navOverview',
  datasets: 'navDatasets',
  compare: 'navCompare',
  traces: 'navTraces',
  review: 'navReview',
  targets: 'navTargets',
};

export function Topbar({
  lang,
  theme,
  view,
  activeAgent,
  activeRun,
  authRequired,
  userRole,
  onOpenAuth,
  onToggleMobile,
  onSetTheme,
  onSetLang,
  onOpenImport,
  onOpenRun,
}: TopbarProps) {
  const runLabel = activeRun
    ? lang === 'zh'
      ? `第 ${activeRun.seq} 次评测`
      : activeRun.label
    : lang === 'zh'
      ? '尚未评测'
      : 'No Run';

  return (
    <header className="topbar">
      <div className="topbar-left">
        <button type="button" className="menu-toggle" onClick={onToggleMobile} aria-label="Menu">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
            <path d="M2.5 4.2h11M2.5 8h11M2.5 11.8h11" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
        </button>
        <h1 style={{ margin: 0, fontSize: 15.5, fontWeight: 650, letterSpacing: '-0.02em', whiteSpace: 'nowrap' }}>
          {tr(lang, VIEW_TITLE_KEY[view])}
        </h1>
        <span className="chip mono hide-lg">
          <span className="dot" style={{ background: 'var(--jade)' }} />
          <span>{runLabel}</span>
        </span>
        {activeAgent && <span className="chip chip-indigo hide-xl">{activeAgent.short_name}</span>}
      </div>

      <div className="topbar-right">
        <div className="seg" role="group" aria-label="Theme">
          <button type="button" className={`seg-btn ${theme === 'light' ? 'is-active' : ''}`} onClick={() => onSetTheme('light')}>
            {tr(lang, 'themeLight')}
          </button>
          <button type="button" className={`seg-btn ${theme === 'dark' ? 'is-active' : ''}`} onClick={() => onSetTheme('dark')}>
            {tr(lang, 'themeDark')}
          </button>
        </div>
        <div className="seg" role="group" aria-label="Language">
          <button type="button" className={`seg-btn ${lang === 'zh' ? 'is-active' : ''}`} onClick={() => onSetLang('zh')}>
            中文
          </button>
          <button type="button" className={`seg-btn ${lang === 'en' ? 'is-active' : ''}`} onClick={() => onSetLang('en')}>
            EN
          </button>
        </div>
        {onOpenAuth && (
          <button
            type="button"
            className="btn-ghost"
            style={{ fontSize: 11.5, padding: '6px 10px' }}
            onClick={onOpenAuth}
            title={lang === 'zh' ? '配置或切换 RBAC 访问令牌' : 'Manage RBAC access token'}
          >
            <span className="dot" style={{ background: authRequired ? 'var(--jade)' : 'var(--ink-muted)' }} />
            <span className="mono">{userRole || 'auth'}</span>
          </button>
        )}
        <button type="button" className="btn-ghost" onClick={onOpenImport} title={tr(lang, 'btnImportQuick')}>
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
            <path d="M8 10.5V2.8M8 2.8L5.2 5.6M8 2.8L10.8 5.6M2.8 11.2v1.3a1 1 0 0 0 1 1h8.4a1 1 0 0 0 1-1v-1.3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span className="btn-import-label">{tr(lang, 'btnImportQuick')}</span>
        </button>
        <button type="button" className="btn-primary" onClick={onOpenRun}>
          <svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor">
            <path d="M4.2 2.8a.9.9 0 0 1 1.36-.77l8.2 5.2a.9.9 0 0 1 0 1.54l-8.2 5.2A.9.9 0 0 1 4.2 13.2V2.8z" />
          </svg>
          <span>{tr(lang, 'btnLaunch')}</span>
        </button>
      </div>
    </header>
  );
}
