import { useState } from 'react';
import { evalApi, getAuthToken, setAuthToken } from '../api';
import type { LangMode, UserRole } from '../types';

interface AuthGateModalProps {
  lang: LangMode;
  onAuthenticated: (role: UserRole) => void;
  onClose: () => void;
}

export function AuthGateModal({ lang, onAuthenticated, onClose }: AuthGateModalProps) {
  const [token, setToken] = useState(getAuthToken());
  const [error, setError] = useState('');
  const [checking, setChecking] = useState(false);

  const handleSubmit = async () => {
    setChecking(true);
    setError('');
    setAuthToken(token);
    try {
      const me = await evalApi.authMe();
      onAuthenticated(me.role);
      onClose();
    } catch (e) {
      setError((e as Error).message || 'Token invalid');
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="modal-wrap" onClick={onClose}>
      <div className="modal-box" style={{ width: 'min(440px, 94vw)' }} onClick={(e) => e.stopPropagation()}>
        <div style={{ padding: '18px 22px', borderBottom: '1px solid var(--border-soft)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>
            {lang === 'zh' ? '身份令牌鉴权 (RBAC)' : 'Access Token Authentication'}
          </h3>
          <button type="button" className="btn-ghost" style={{ padding: '4px 9px' }} onClick={onClose}>
            ✕
          </button>
        </div>
        <div style={{ padding: '18px 22px', display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ fontSize: 12.5, color: 'var(--ink-secondary)', lineHeight: 1.6 }}>
            {lang === 'zh'
              ? '服务端已启用 RBAC 令牌保护。请输入 Admin / Reviewer / Viewer Bearer Token 以继续访问。'
              : 'Server RBAC is enabled. Enter your Admin, Reviewer, or Viewer bearer token.'}
          </div>
          <input
            type="password"
            className="input mono"
            placeholder="Bearer Token..."
            value={token}
            onChange={(e) => setToken(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void handleSubmit();
            }}
          />
          {error && (
            <div style={{ fontSize: 12, color: 'var(--rose)', background: 'var(--rose-soft)', padding: '8px 10px', borderRadius: 8 }}>
              {error}
            </div>
          )}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
            <button
              type="button"
              className="btn-ghost"
              onClick={() => {
                setAuthToken('');
                setToken('');
              }}
            >
              {lang === 'zh' ? '清除令牌' : 'Clear'}
            </button>
            <button type="button" className="btn-primary" disabled={checking} onClick={() => void handleSubmit()}>
              {checking ? (lang === 'zh' ? '验证中...' : 'Verifying...') : lang === 'zh' ? '验证并登录' : 'Sign In'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
