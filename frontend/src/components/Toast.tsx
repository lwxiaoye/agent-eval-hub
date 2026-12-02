import type { ToastKind } from '../types';

export function Toast({ message, kind }: { message: string | null; kind: ToastKind }) {
  if (!message) return null;
  const cls = kind === 'success' ? 'is-success' : kind === 'error' ? 'is-error' : '';
  return (
    <div className={`toast ${cls}`} role="status">
      {kind === 'success' ? (
        <svg width="15" height="15" viewBox="0 0 16 16" fill="none" style={{ flexShrink: 0 }}>
          <circle cx="8" cy="8" r="7" fill="currentColor" opacity="0.16" />
          <path d="M4.8 8.2L7 10.4L11.4 5.8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      ) : kind === 'error' ? (
        <svg width="15" height="15" viewBox="0 0 16 16" fill="none" style={{ flexShrink: 0 }}>
          <circle cx="8" cy="8" r="7" fill="currentColor" opacity="0.16" />
          <path d="M8 4.8v3.8M8 11.2h.01" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      ) : (
        <span className="dot" style={{ background: 'var(--slate-indigo)' }} />
      )}
      <span>{message}</span>
    </div>
  );
}
