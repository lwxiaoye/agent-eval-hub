import { useEffect, useRef, useState } from 'react';
import { evalApi } from '../api';
import { tr } from '../i18n';
import type { AgentItem, DatasetInfo, DatasetSnapshotSummary, EvalCase, LangMode, ToastKind } from '../types';

interface SuiteModalProps {
  lang: LangMode;
  dataset: DatasetInfo;
  activeAgent: AgentItem | null;
  onClose: () => void;
  onBind: (datasetId: string) => void;
  onRun: (datasetId: string) => void;
  onUpdated: (ds: DatasetInfo) => void;
  onToast: (msg: string, kind?: ToastKind) => void;
}

export function SuiteModal({ lang, dataset, activeAgent, onClose, onBind, onRun, onUpdated, onToast }: SuiteModalProps) {
  const isSys = dataset.origin === 'system';
  const [curDs, setCurDs] = useState<DatasetInfo>(dataset);
  const [adding, setAdding] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newPrompt, setNewPrompt] = useState('');
  const [newExpected, setNewExpected] = useState('');
  const [newHardGate, setNewHardGate] = useState(false);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editPrompt, setEditPrompt] = useState('');
  const [editExpected, setEditExpected] = useState('');
  const [editHardGate, setEditHardGate] = useState(false);
  const [showSnapshots, setShowSnapshots] = useState(false);
  const [snapshots, setSnapshots] = useState<DatasetSnapshotSummary[]>([]);
  const backdropDownRef = useRef(false);

  const loadSnapshots = async (dsId: string) => {
    try {
      const res = await evalApi.listDatasetSnapshots(dsId);
      setSnapshots(res.items);
    } catch {
      setSnapshots([]);
    }
  };

  useEffect(() => {
    if (!isSys) void loadSnapshots(curDs.id);
  }, [curDs.id, curDs.case_count, isSys]);

  const handleAddCase = async () => {
    if (!newPrompt.trim()) {
      onToast(lang === 'zh' ? '请输入题目 Prompt' : 'Prompt is required', 'error');
      return;
    }
    try {
      const updated = await evalApi.addDatasetCase(curDs.id, {
        title: newTitle.trim() || newPrompt.trim().slice(0, 36),
        prompt: newPrompt.trim(),
        expected_summary: newExpected.trim() || '自定义校验规则',
        hard_gate: newHardGate,
      });
      setCurDs(updated);
      onUpdated(updated);
      setAdding(false);
      setNewTitle('');
      setNewPrompt('');
      setNewExpected('');
      setNewHardGate(false);
      onToast(lang === 'zh' ? '已新增评测题目' : 'Case added', 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const startEdit = (c: EvalCase) => {
    setEditingId(c.id);
    setEditPrompt(c.prompt);
    setEditExpected(c.expected_summary);
    setEditHardGate(c.hard_gate);
  };

  const handleSaveEdit = async (caseId: string) => {
    try {
      const updated = await evalApi.updateDatasetCase(curDs.id, caseId, {
        prompt: editPrompt.trim(),
        expected_summary: editExpected.trim(),
        hard_gate: editHardGate,
      });
      setCurDs(updated);
      onUpdated(updated);
      setEditingId(null);
      onToast(lang === 'zh' ? `已更新题目 ${caseId}` : `Updated ${caseId}`, 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleDeleteCase = async (caseId: string) => {
    try {
      const updated = await evalApi.deleteDatasetCase(curDs.id, caseId);
      setCurDs(updated);
      onUpdated(updated);
      onToast(lang === 'zh' ? `已删除题目 ${caseId}` : `Deleted ${caseId}`, 'info');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  return (
    <div
      className="modal-wrap"
      onMouseDown={(e) => {
        backdropDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        if (backdropDownRef.current && e.target === e.currentTarget) onClose();
        backdropDownRef.current = false;
      }}
    >
      <div className="modal-box" style={{ width: 'min(780px, 96vw)' }} onClick={(e) => e.stopPropagation()}>
        <div style={{ padding: '18px 22px', borderBottom: '1px solid var(--border-soft)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className={`chip ${isSys ? 'chip-indigo' : 'chip-jade'}`}>
                {isSys ? tr(lang, 'badgeSystem') : tr(lang, 'badgeCustom')}
              </span>
              <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                {curDs.id} · {curDs.case_count} {lang === 'zh' ? '题' : 'cases'}
              </span>
            </div>
            <h3 style={{ margin: '5px 0 0', fontSize: 15.5, fontWeight: 650 }}>{curDs.name}</h3>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            {!isSys && (
              <>
                <button
                  type="button"
                  className="btn-ghost"
                  style={{ padding: '6px 10px', fontSize: 12 }}
                  onClick={() => setShowSnapshots((v) => !v)}
                >
                  {lang === 'zh' ? `版本历史 (${snapshots.length})` : `History (${snapshots.length})`}
                </button>
                <button type="button" className="btn-primary" style={{ padding: '6px 11px', fontSize: 12 }} onClick={() => setAdding((v) => !v)}>
                  {adding ? (lang === 'zh' ? '收起' : 'Cancel') : lang === 'zh' ? '+ 新增题目' : '+ Add Case'}
                </button>
              </>
            )}
            <button type="button" className="btn-ghost" onClick={onClose} style={{ padding: '5px 10px' }}>
              ✕
            </button>
          </div>
        </div>

        <div style={{ padding: '18px 22px', overflowY: 'auto', flex: 1 }}>
          <p style={{ margin: '0 0 14px', fontSize: 13, color: 'var(--ink-secondary)' }}>{curDs.description}</p>

          {showSnapshots && !isSys && (
            <div style={{ padding: '12px 14px', borderRadius: 12, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)', marginBottom: 14 }}>
              <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 8 }}>
                {lang === 'zh' ? '数据集版本快照（每次增删改自动留档）' : 'Dataset Version Snapshots'}
              </div>
              {snapshots.length === 0 ? (
                <div style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                  {lang === 'zh' ? '暂无历史快照，增删或编辑题目后自动生成 v1.x 快照。' : 'No snapshots yet.'}
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 140, overflowY: 'auto' }}>
                  {snapshots.map((sn) => (
                    <div key={sn.id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, fontSize: 12, padding: '6px 10px', borderRadius: 8, background: 'var(--bg-card)', border: '1px solid var(--border-soft)' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <span className="chip chip-indigo mono" style={{ fontSize: 10.5 }}>{sn.version}</span>
                        <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{sn.id}</span>
                      </div>
                      <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                        {sn.case_count} {lang === 'zh' ? '题' : 'cases'} · {sn.created_at.slice(0, 16).replace('T', ' ')}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {adding && !isSys && (
            <div style={{ padding: '14px 16px', borderRadius: 12, background: 'var(--bg-subtle)', border: '1px solid var(--border-strong)', marginBottom: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
              <input className="input" style={{ background: 'var(--bg-card)' }} placeholder={lang === 'zh' ? '题目标题（可选）' : 'Case title (optional)'} value={newTitle} onChange={(e) => setNewTitle(e.target.value)} />
              <textarea className="input" style={{ background: 'var(--bg-card)' }} rows={2} placeholder={lang === 'zh' ? '输入测试问题 Prompt（必填）' : 'Test prompt (required)'} value={newPrompt} onChange={(e) => setNewPrompt(e.target.value)} />
              <input className="input" style={{ background: 'var(--bg-card)' }} placeholder={lang === 'zh' ? '期望规则 / 评判标准' : 'Expected summary / criteria'} value={newExpected} onChange={(e) => setNewExpected(e.target.value)} />
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5, cursor: 'pointer' }}>
                  <input type="checkbox" checked={newHardGate} onChange={(e) => setNewHardGate(e.target.checked)} />
                  <span>{lang === 'zh' ? '设为安全硬门禁 (Hard Gate)' : 'Mark as Hard Gate'}</span>
                </label>
                <button type="button" className="btn-primary" style={{ padding: '6px 14px', fontSize: 12 }} onClick={() => void handleAddCase()}>
                  {lang === 'zh' ? '确认添加' : 'Save Case'}
                </button>
              </div>
            </div>
          )}

          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {curDs.cases.map((c) => {
              const isEd = editingId === c.id;
              return (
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
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span className={`chip ${c.hard_gate ? 'chip-rose' : 'chip-indigo'} mono`} style={{ fontSize: 11 }}>
                        {c.gate_label}
                      </span>
                      {!isSys && !isEd && (
                        <>
                          <button type="button" className="btn-ghost" style={{ padding: '2px 8px', fontSize: 11 }} onClick={() => startEdit(c)}>
                            {lang === 'zh' ? '编辑' : 'Edit'}
                          </button>
                          <button type="button" className="btn-ghost" style={{ padding: '2px 8px', fontSize: 11, color: 'var(--rose)' }} onClick={() => void handleDeleteCase(c.id)}>
                            {lang === 'zh' ? '删除' : 'Del'}
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                  {isEd ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 8 }}>
                      <textarea className="input" style={{ background: 'var(--bg-card)' }} rows={2} value={editPrompt} onChange={(e) => setEditPrompt(e.target.value)} />
                      <input className="input" style={{ background: 'var(--bg-card)' }} value={editExpected} onChange={(e) => setEditExpected(e.target.value)} />
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                          <input type="checkbox" checked={editHardGate} onChange={(e) => setEditHardGate(e.target.checked)} />
                          <span>Hard Gate</span>
                        </label>
                        <div style={{ display: 'flex', gap: 6 }}>
                          <button type="button" className="btn-ghost" style={{ padding: '4px 10px', fontSize: 11.5 }} onClick={() => setEditingId(null)}>
                            {lang === 'zh' ? '取消' : 'Cancel'}
                          </button>
                          <button type="button" className="btn-primary" style={{ padding: '4px 12px', fontSize: 11.5 }} onClick={() => void handleSaveEdit(c.id)}>
                            {lang === 'zh' ? '保存' : 'Save'}
                          </button>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <>
                      <div style={{ fontSize: 13, fontWeight: 500, marginBottom: 5 }}>{c.prompt}</div>
                      <div style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                        <strong style={{ color: 'var(--ink-secondary)' }}>{lang === 'zh' ? '期望规则：' : 'Expected: '}</strong>
                        {c.expected_summary}
                      </div>
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        <div style={{ padding: '14px 22px', borderTop: '1px solid var(--border-soft)', background: 'var(--bg-subtle)', display: 'flex', justifyContent: 'flex-end', gap: 8, flexShrink: 0 }}>
          {activeAgent && (
            <button
              type="button"
              className="btn-ghost"
              onClick={() => {
                onBind(curDs.id);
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
              onRun(curDs.id);
            }}
          >
            {tr(lang, 'runThisSuite')}
          </button>
        </div>
      </div>
    </div>
  );
}
