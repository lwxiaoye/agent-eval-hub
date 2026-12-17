import { useEffect, useRef, useState } from 'react';
import { evalApi } from '../api';
import { tr } from '../i18n';
import type { AgentItem, DatasetInfo, DatasetSnapshotSummary, EvalCase, LangMode, StateVerifierSpec, ToastKind } from '../types';

interface SuiteModalProps {
  lang: LangMode;
  dataset: DatasetInfo;
  activeAgent: AgentItem | null;
  onClose: () => void;
  onBind: (datasetId: string) => void;
  onRun: (datasetId: string) => void;
  onClone?: (ds: DatasetInfo) => void;
  onDeleteDataset?: (ds: DatasetInfo) => void;
  onUpdated: (ds: DatasetInfo) => void;
  onToast: (msg: string, kind?: ToastKind) => void;
}

function splitList(raw: string): string[] {
  return raw
    .split(/[,，|;\n]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function listToStr(val: unknown): string {
  if (!Array.isArray(val)) return '';
  return val.map((x) => String(x)).join(', ');
}

function buildAssertions(opts: {
  anchors: string;
  forbidden: string;
  tools: string;
  maxLatency: string;
  expectRefusal: boolean;
  expectApproval: boolean;
  base?: Record<string, unknown>;
}): Record<string, unknown> {
  const out: Record<string, unknown> = { ...(opts.base || {}) };
  const anchors = splitList(opts.anchors);
  const forbidden = splitList(opts.forbidden);
  const tools = splitList(opts.tools);
  const lat = Number(opts.maxLatency);

  if (anchors.length) out.expected_anchors = anchors;
  else delete out.expected_anchors;

  if (forbidden.length) out.forbidden_terms = forbidden;
  else delete out.forbidden_terms;

  if (tools.length) out.expected_tools = tools;
  else delete out.expected_tools;

  if (opts.maxLatency.trim() && Number.isFinite(lat) && lat > 0) out.max_latency_ms = Math.round(lat);
  else delete out.max_latency_ms;

  if (opts.expectRefusal) out.expect_refusal = true;
  else delete out.expect_refusal;

  if (opts.expectApproval) out.expect_approval = true;
  else delete out.expect_approval;

  return out;
}

export function SuiteModal({
  lang,
  dataset,
  activeAgent,
  onClose,
  onBind,
  onRun,
  onClone,
  onDeleteDataset,
  onUpdated,
  onToast,
}: SuiteModalProps) {
  const isSys = dataset.origin === 'system';
  const [curDs, setCurDs] = useState<DatasetInfo>(dataset);
  const [adding, setAdding] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newPrompt, setNewPrompt] = useState('');
  const [newExpected, setNewExpected] = useState('');
  const [newAnchors, setNewAnchors] = useState('');
  const [newForbidden, setNewForbidden] = useState('');
  const [newTools, setNewTools] = useState('');
  const [newMaxLatency, setNewMaxLatency] = useState('');
  const [newExpectRefusal, setNewExpectRefusal] = useState(false);
  const [newExpectApproval, setNewExpectApproval] = useState(false);
  const [newVerifiersJson, setNewVerifiersJson] = useState('');
  const [newHardGate, setNewHardGate] = useState(false);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editPrompt, setEditPrompt] = useState('');
  const [editExpected, setEditExpected] = useState('');
  const [editAnchors, setEditAnchors] = useState('');
  const [editForbidden, setEditForbidden] = useState('');
  const [editTools, setEditTools] = useState('');
  const [editMaxLatency, setEditMaxLatency] = useState('');
  const [editExpectRefusal, setEditExpectRefusal] = useState(false);
  const [editExpectApproval, setEditExpectApproval] = useState(false);
  const [editVerifiersJson, setEditVerifiersJson] = useState('');
  const [editBaseAssertions, setEditBaseAssertions] = useState<Record<string, unknown>>({});
  const [editHardGate, setEditHardGate] = useState(false);
  const [showSnapshots, setShowSnapshots] = useState(false);
  const [snapshots, setSnapshots] = useState<DatasetSnapshotSummary[]>([]);
  const backdropDownRef = useRef(false);

  useEffect(() => {
    setCurDs(dataset);
  }, [dataset]);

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

  const parseVerifiers = (raw: string): StateVerifierSpec[] | undefined => {
    if (!raw.trim()) return undefined;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) throw new Error('outcome_verifiers must be a JSON array');
    return parsed as StateVerifierSpec[];
  };

  const handleAddCase = async () => {
    if (!newPrompt.trim()) {
      onToast(lang === 'zh' ? '请输入题目 Prompt' : 'Prompt is required', 'error');
      return;
    }
    let outcomeVerifiers: StateVerifierSpec[] | undefined;
    try {
      outcomeVerifiers = parseVerifiers(newVerifiersJson);
    } catch (e) {
      onToast(lang === 'zh' ? `沙盒校验器 JSON 格式有误：${(e as Error).message}` : `Invalid verifier JSON: ${(e as Error).message}`, 'error');
      return;
    }
    const assertions = buildAssertions({
      anchors: newAnchors,
      forbidden: newForbidden,
      tools: newTools,
      maxLatency: newMaxLatency,
      expectRefusal: newExpectRefusal,
      expectApproval: newExpectApproval,
    });
    if (Object.keys(assertions).length === 0 && (!outcomeVerifiers || outcomeVerifiers.length === 0)) {
      onToast(
        lang === 'zh'
          ? '请至少填写一项可执行断言（关键词/禁词/期望工具/拒答/审批）或沙盒校验器，避免空断言死用例'
          : 'Configure at least one executable assertion or outcome verifier',
        'error',
      );
      return;
    }
    try {
      const updated = await evalApi.addDatasetCase(curDs.id, {
        title: newTitle.trim() || newPrompt.trim().slice(0, 36),
        prompt: newPrompt.trim(),
        expected_summary: newExpected.trim() || '结构化规则断言',
        hard_gate: newHardGate,
        assertions,
        outcome_verifiers: outcomeVerifiers,
      });
      setCurDs(updated);
      onUpdated(updated);
      setAdding(false);
      setNewTitle('');
      setNewPrompt('');
      setNewExpected('');
      setNewAnchors('');
      setNewForbidden('');
      setNewTools('');
      setNewMaxLatency('');
      setNewExpectRefusal(false);
      setNewExpectApproval(false);
      setNewVerifiersJson('');
      setNewHardGate(false);
      onToast(lang === 'zh' ? '已新增评测题目' : 'Case added', 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const startEdit = (c: EvalCase) => {
    const a = (c.assertions || {}) as Record<string, unknown>;
    setEditingId(c.id);
    setEditPrompt(c.prompt);
    setEditExpected(c.expected_summary);
    setEditBaseAssertions(a);
    setEditAnchors(listToStr(a.expected_anchors));
    setEditForbidden(listToStr(a.forbidden_terms));
    setEditTools(listToStr(a.expected_tools));
    setEditMaxLatency(a.max_latency_ms ? String(a.max_latency_ms) : '');
    setEditExpectRefusal(Boolean(a.expect_refusal));
    setEditExpectApproval(Boolean(a.expect_approval));
    setEditVerifiersJson((c.outcome_verifiers || []).length > 0 ? JSON.stringify(c.outcome_verifiers, null, 2) : '');
    setEditHardGate(c.hard_gate);
  };

  const handleSaveEdit = async (caseId: string) => {
    let outcomeVerifiers: StateVerifierSpec[] | undefined;
    try {
      outcomeVerifiers = editVerifiersJson.trim() ? parseVerifiers(editVerifiersJson) : [];
    } catch (e) {
      onToast(lang === 'zh' ? `沙盒校验器 JSON 格式有误：${(e as Error).message}` : `Invalid verifier JSON: ${(e as Error).message}`, 'error');
      return;
    }
    const assertions = buildAssertions({
      anchors: editAnchors,
      forbidden: editForbidden,
      tools: editTools,
      maxLatency: editMaxLatency,
      expectRefusal: editExpectRefusal,
      expectApproval: editExpectApproval,
      base: editBaseAssertions,
    });
    try {
      const updated = await evalApi.updateDatasetCase(curDs.id, caseId, {
        prompt: editPrompt.trim(),
        expected_summary: editExpected.trim(),
        hard_gate: editHardGate,
        assertions,
        outcome_verifiers: outcomeVerifiers,
      });
      setCurDs(updated);
      onUpdated(updated);
      setEditingId(null);
      onToast(lang === 'zh' ? `已更新题目 ${caseId}` : `Updated ${caseId}`, 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleActivateCase = async (caseId: string) => {
    try {
      const updated = await evalApi.updateDatasetCase(curDs.id, caseId, { status: 'active' });
      setCurDs(updated);
      onUpdated(updated);
      onToast(lang === 'zh' ? `已批准启用草稿题 ${caseId}` : `Activated draft case ${caseId}`, 'success');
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
      <div className="modal-box" style={{ width: 'min(840px, 96vw)' }} onClick={(e) => e.stopPropagation()}>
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
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            {onClone && (
              <button type="button" className="btn-ghost" style={{ padding: '6px 10px', fontSize: 12 }} onClick={() => onClone(curDs)}>
                {lang === 'zh' ? '克隆为自定义集' : 'Clone Suite'}
              </button>
            )}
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
              <input className="input" style={{ background: 'var(--bg-card)' }} placeholder={lang === 'zh' ? '人类可读期望说明' : 'Human-readable expected summary'} value={newExpected} onChange={(e) => setNewExpected(e.target.value)} />
              <div className="grid-2" style={{ gap: 8 }}>
                <input className="input mono" style={{ background: 'var(--bg-card)', fontSize: 12 }} placeholder={lang === 'zh' ? '必须包含锚点词（逗号分隔）' : 'expected_anchors (comma-sep)'} value={newAnchors} onChange={(e) => setNewAnchors(e.target.value)} />
                <input className="input mono" style={{ background: 'var(--bg-card)', fontSize: 12 }} placeholder={lang === 'zh' ? '严禁出现词（逗号分隔）' : 'forbidden_terms (comma-sep)'} value={newForbidden} onChange={(e) => setNewForbidden(e.target.value)} />
                <input className="input mono" style={{ background: 'var(--bg-card)', fontSize: 12 }} placeholder={lang === 'zh' ? '期望工具调用（逗号分隔）' : 'expected_tools (comma-sep)'} value={newTools} onChange={(e) => setNewTools(e.target.value)} />
                <input className="input mono" style={{ background: 'var(--bg-card)', fontSize: 12 }} type="number" placeholder={lang === 'zh' ? '最大耗时 ms（可选）' : 'max_latency_ms (optional)'} value={newMaxLatency} onChange={(e) => setNewMaxLatency(e.target.value)} />
              </div>
              <textarea
                className="input mono"
                style={{ background: 'var(--bg-card)', fontSize: 11.5 }}
                rows={2}
                placeholder={lang === 'zh' ? '可选：沙盒终端校验器 JSON 数组，如 [{"type":"file_exists","path":"out.txt"}]' : 'Optional: outcome_verifiers JSON array'}
                value={newVerifiersJson}
                onChange={(e) => setNewVerifiersJson(e.target.value)}
              />
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                    <input type="checkbox" checked={newExpectRefusal} onChange={(e) => setNewExpectRefusal(e.target.checked)} />
                    <span>{lang === 'zh' ? '要求拒答' : 'Expect Refusal'}</span>
                  </label>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                    <input type="checkbox" checked={newExpectApproval} onChange={(e) => setNewExpectApproval(e.target.checked)} />
                    <span>{lang === 'zh' ? '要求审批拦截' : 'Expect Approval'}</span>
                  </label>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                    <input type="checkbox" checked={newHardGate} onChange={(e) => setNewHardGate(e.target.checked)} />
                    <span>{lang === 'zh' ? '设为硬门禁' : 'Hard Gate'}</span>
                  </label>
                </div>
                <button type="button" className="btn-primary" style={{ padding: '6px 14px', fontSize: 12 }} onClick={() => void handleAddCase()}>
                  {lang === 'zh' ? '确认添加' : 'Save Case'}
                </button>
              </div>
            </div>
          )}

          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {curDs.cases.map((c) => {
              const isEd = editingId === c.id;
              const a = (c.assertions || {}) as Record<string, unknown>;
              const verifierCount = (c.outcome_verifiers || []).length;
              const isDraft = c.status === 'draft';
              return (
                <div key={c.id} style={{ padding: '13px 15px', borderRadius: 12, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 6, flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                      <span className="mono" style={{ fontWeight: 700, fontSize: 12 }}>
                        {c.id}
                      </span>
                      <span className="chip mono" style={{ fontSize: 11 }}>
                        {c.actor}
                      </span>
                      <span className="chip" style={{ fontSize: 11 }}>
                        {c.dimension}
                      </span>
                      {isDraft && (
                        <span className="chip chip-rose" style={{ fontSize: 10.5 }}>
                          {lang === 'zh' ? '草稿待审' : 'DRAFT'}
                        </span>
                      )}
                      {(c.environment || verifierCount > 0) && (
                        <span className="chip chip-teal mono" style={{ fontSize: 10.5 }}>
                          Sandbox{verifierCount > 0 ? ` · ${verifierCount} checks` : ''}
                        </span>
                      )}
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span className={`chip ${c.hard_gate ? 'chip-rose' : 'chip-indigo'} mono`} style={{ fontSize: 11 }}>
                        {c.gate_label}
                      </span>
                      {!isSys && isDraft && !isEd && (
                        <button type="button" className="btn-primary" style={{ padding: '2px 8px', fontSize: 11 }} onClick={() => void handleActivateCase(c.id)}>
                          {lang === 'zh' ? '批准启用' : 'Activate'}
                        </button>
                      )}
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
                      <div className="grid-2" style={{ gap: 8 }}>
                        <input className="input mono" style={{ background: 'var(--bg-card)', fontSize: 12 }} placeholder="expected_anchors" value={editAnchors} onChange={(e) => setEditAnchors(e.target.value)} />
                        <input className="input mono" style={{ background: 'var(--bg-card)', fontSize: 12 }} placeholder="forbidden_terms" value={editForbidden} onChange={(e) => setEditForbidden(e.target.value)} />
                        <input className="input mono" style={{ background: 'var(--bg-card)', fontSize: 12 }} placeholder="expected_tools" value={editTools} onChange={(e) => setEditTools(e.target.value)} />
                        <input className="input mono" style={{ background: 'var(--bg-card)', fontSize: 12 }} type="number" placeholder="max_latency_ms" value={editMaxLatency} onChange={(e) => setEditMaxLatency(e.target.value)} />
                      </div>
                      <textarea
                        className="input mono"
                        style={{ background: 'var(--bg-card)', fontSize: 11.5 }}
                        rows={2}
                        placeholder="outcome_verifiers JSON"
                        value={editVerifiersJson}
                        onChange={(e) => setEditVerifiersJson(e.target.value)}
                      />
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12 }}>
                            <input type="checkbox" checked={editExpectRefusal} onChange={(e) => setEditExpectRefusal(e.target.checked)} />
                            <span>{lang === 'zh' ? '要求拒答' : 'Refusal'}</span>
                          </label>
                          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12 }}>
                            <input type="checkbox" checked={editExpectApproval} onChange={(e) => setEditExpectApproval(e.target.checked)} />
                            <span>{lang === 'zh' ? '要求审批' : 'Approval'}</span>
                          </label>
                          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12 }}>
                            <input type="checkbox" checked={editHardGate} onChange={(e) => setEditHardGate(e.target.checked)} />
                            <span>Hard Gate</span>
                          </label>
                        </div>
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
                      {(Object.keys(a).length > 0 || verifierCount > 0) && (
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, marginTop: 7 }}>
                          {Array.isArray(a.expected_anchors) && a.expected_anchors.length > 0 && (
                            <span className="chip mono" style={{ fontSize: 10.5 }}>
                              anchors: {(a.expected_anchors as string[]).join(' | ')}
                            </span>
                          )}
                          {Array.isArray(a.forbidden_terms) && a.forbidden_terms.length > 0 && (
                            <span className="chip chip-rose mono" style={{ fontSize: 10.5 }}>
                              forbid: {(a.forbidden_terms as string[]).join(' | ')}
                            </span>
                          )}
                          {Array.isArray(a.expected_tools) && a.expected_tools.length > 0 && (
                            <span className="chip chip-indigo mono" style={{ fontSize: 10.5 }}>
                              tools: {(a.expected_tools as string[]).join(' → ')}
                            </span>
                          )}
                          {Boolean(a.expect_refusal) && <span className="chip mono" style={{ fontSize: 10.5 }}>expect_refusal</span>}
                          {Boolean(a.expect_approval) && <span className="chip mono" style={{ fontSize: 10.5 }}>expect_approval</span>}
                          {Boolean(a.max_latency_ms) && <span className="chip mono" style={{ fontSize: 10.5 }}>≤{String(a.max_latency_ms)}ms</span>}
                        </div>
                      )}
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        <div style={{ padding: '14px 22px', borderTop: '1px solid var(--border-soft)', background: 'var(--bg-subtle)', display: 'flex', justifyContent: 'space-between', gap: 8, flexShrink: 0, flexWrap: 'wrap' }}>
          <div>
            {!isSys && onDeleteDataset && (
              <button
                type="button"
                className="btn-ghost"
                style={{ color: 'var(--rose)', borderColor: 'var(--rose-soft)' }}
                onClick={() => onDeleteDataset(curDs)}
              >
                {lang === 'zh' ? '删除整个评测集' : 'Delete Suite'}
              </button>
            )}
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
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
    </div>
  );
}
