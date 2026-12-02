import { tr } from '../i18n';
import type { AgentItem, DatasetInfo, LangMode } from '../types';

interface SuiteModalProps {
  lang: LangMode;
  dataset: DatasetInfo;
  activeAgent: AgentItem | null;
  onClose: () => void;
  onBind: (datasetId: string) => void;
  onRun: (datasetId: string) => void;
}

export function SuiteModal({ lang, dataset, activeAgent, onClose, onBind, onRun }: SuiteModalProps) {
  const isSys = dataset.origin === 'system';
  return (
    <div className="modal-wrap" onClick={onClose}>
      <div className="modal-box" style={{ width: 'min(760px, 96vw)' }} onClick={(e) => e.stopPropagation()}>
        <div style={{ padding: '18px 22px', borderBottom: '1px solid var(--border-soft)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className={`chip ${isSys ? 'chip-indigo' : 'chip-jade'}`}>
                {isSys ? tr(lang, 'badgeSystem') : tr(lang, 'badgeCustom')}
              </span>
              <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                {dataset.id}
              </span>
            </div>
            <h3 style={{ margin: '5px 0 0', fontSize: 15.5, fontWeight: 650 }}>{dataset.name}</h3>
          </div>
          <button type="button" className="btn-ghost" onClick={onClose} style={{ padding: '5px 10px' }}>
            ✕
          </button>
        </div>

        <div style={{ padding: '18px 22px', overflowY: 'auto', flex: 1 }}>
          <p style={{ margin: '0 0 14px', fontSize: 13, color: 'var(--ink-secondary)' }}>{dataset.description}</p>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {dataset.cases.map((c) => (
              <div key={c.id} style={{ padding: '13px 15px', borderRadius: 12, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 6, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span className="mono" style={{ fontWeight: 700, fontSize: 12 }}>
                      {c.id}
                    </span>
                    <span className="chip mono" style={{ fontSize: 11 }}>
                      {c.actor}
                    </span>
                    <span className="chip" style={{ fontSize: 11 }}>
                      {c.dimension}
                    </span>
                  </div>
                  <span className={`chip ${c.hard_gate ? 'chip-rose' : 'chip-indigo'} mono`} style={{ fontSize: 11 }}>
                    {c.gate_label}
                  </span>
                </div>
                <div style={{ fontSize: 13, fontWeight: 500, marginBottom: 5 }}>{c.prompt}</div>
                <div style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                  <strong style={{ color: 'var(--ink-secondary)' }}>{lang === 'zh' ? '期望规则：' : 'Expected: '}</strong>
                  {c.expected_summary}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div style={{ padding: '14px 22px', borderTop: '1px solid var(--border-soft)', background: 'var(--bg-subtle)', display: 'flex', justifyContent: 'flex-end', gap: 8, flexShrink: 0 }}>
          {activeAgent && (
            <button
              type="button"
              className="btn-ghost"
              onClick={() => {
                onBind(dataset.id);
                onClose();
              }}
            >
              + {lang === 'zh' ? `绑定至 ${activeAgent.short_name}` : `Bind to ${activeAgent.short_name}`}
            </button>
          )}
          <button
            type="button"
            className="btn-primary"
            onClick={() => {
              onClose();
              onRun(dataset.id);
            }}
          >
            {tr(lang, 'runThisSuite')}
          </button>
        </div>
      </div>
    </div>
  );
}
