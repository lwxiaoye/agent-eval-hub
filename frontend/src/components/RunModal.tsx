import { useRef, useState } from 'react';
import { PROTO_LABELS, tr } from '../i18n';
import type { AgentItem, DatasetInfo, JudgeTemplateInfo, LangMode } from '../types';
import { CheckSvg } from './Icons';

interface RunModalProps {
  lang: LangMode;
  agents: AgentItem[];
  datasets: DatasetInfo[];
  judges: JudgeTemplateInfo[];
  initialAgentId: string;
  onClose: () => void;
  onLaunch: (
    agentId: string,
    datasetIds: string[],
    repeatK: number,
    grader: 'rules' | 'hybrid',
    judgeTemplateIds: string[],
  ) => void;
}

export function RunModal({ lang, agents, datasets, judges, initialAgentId, onClose, onLaunch }: RunModalProps) {
  const [targetId, setTargetId] = useState(initialAgentId || agents[0]?.id || '');
  const [suiteFilter, setSuiteFilter] = useState<'all' | 'system' | 'custom'>('all');
  const [selected, setSelected] = useState<string[]>(() => {
    const bound = datasets.filter((d) => d.bound_agent_ids.includes(initialAgentId)).map((d) => d.id);
    return bound.length ? bound : datasets[0] ? [datasets[0].id] : [];
  });
  const [repeatK, setRepeatK] = useState(1);
  const [grader, setGrader] = useState<'rules' | 'hybrid'>('rules');
  const [selectedJudges, setSelectedJudges] = useState<string[]>(() => (judges[0] ? [judges[0].id] : []));
  const backdropDownRef = useRef(false);

  const target = agents.find((a) => a.id === targetId) || agents[0];
  const visible = datasets.filter((d) => (suiteFilter === 'all' ? true : d.origin === suiteFilter));
  const pickedList = datasets.filter((d) => selected.includes(d.id));
  const totalCases = pickedList.reduce((s, d) => s + d.case_count, 0);
  const estSec = Math.max(2, Math.round(totalCases * repeatK * 0.4));

  const switchTarget = (id: string) => {
    setTargetId(id);
    const bound = datasets.filter((d) => d.bound_agent_ids.includes(id)).map((d) => d.id);
    setSelected(bound.length ? bound : datasets[0] ? [datasets[0].id] : []);
  };

  const toggleSuite = (id: string) => {
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleAll = () => {
    if (selected.length === datasets.length) setSelected([]);
    else setSelected(datasets.map((d) => d.id));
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
      <div className="modal-box" style={{ width: 'min(680px, 95vw)' }} onClick={(e) => e.stopPropagation()}>
        <div style={{ padding: '18px 22px', borderBottom: '1px solid var(--border-soft)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <h3 style={{ margin: 0, fontSize: 16, fontWeight: 650 }}>{tr(lang, 'runModalTitle')}</h3>
              <span className="chip chip-jade mono">Dry-Run Safe</span>
            </div>
            <div style={{ fontSize: 12, color: 'var(--ink-muted)', marginTop: 2 }}>{tr(lang, 'runModalSub')}</div>
          </div>
          <button type="button" className="btn-ghost" onClick={onClose} style={{ padding: '5px 10px' }}>
            ✕
          </button>
        </div>

        <div style={{ padding: '18px 22px', display: 'flex', flexDirection: 'column', gap: 18, overflowY: 'auto', flex: 1 }}>
          <div>
            <div className="field-label" style={{ display: 'flex', justifyContent: 'space-between', gap: 10 }}>
              <span>1. {lang === 'zh' ? '选择被测 Agent' : 'Target Agent'}</span>
              <span className="mono" style={{ fontWeight: 400, color: 'var(--ink-muted)' }}>
                {target?.endpoint}
              </span>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {agents.map((a) => {
                const active = a.id === targetId;
                return (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => switchTarget(a.id)}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 8,
                      padding: '8px 12px',
                      borderRadius: 11,
                      cursor: 'pointer',
                      border: `1.5px solid ${active ? 'var(--ink-primary)' : 'var(--border-soft)'}`,
                      background: active ? 'var(--bg-subtle)' : 'var(--bg-card)',
                      color: 'var(--ink-primary)',
                    }}
                  >
                    <span
                      className="agent-avatar mono"
                      style={{
                        width: 24,
                        height: 24,
                        fontSize: 10,
                        ...(active ? { background: 'var(--accent-ink)', color: 'var(--accent-ink-fg)', borderColor: 'transparent' } : {}),
                      }}
                    >
                      {a.avatar}
                    </span>
                    <span style={{ fontSize: 12.5, fontWeight: active ? 650 : 500 }}>{a.short_name}</span>
                    <span className="mono" style={{ fontSize: 10.5, color: 'var(--ink-muted)' }}>
                      {PROTO_LABELS[a.protocol][lang]}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 10, flexWrap: 'wrap' }}>
              <span className="field-label" style={{ margin: 0 }}>
                2. {lang === 'zh' ? '组合评测集（系统集 + 自定义集自由混选）' : 'Select Suites (System + Custom)'}
              </span>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <div className="seg">
                  <button type="button" className={`seg-btn ${suiteFilter === 'all' ? 'is-active' : ''}`} onClick={() => setSuiteFilter('all')}>
                    {lang === 'zh' ? '全部' : 'All'}
                  </button>
                  <button type="button" className={`seg-btn ${suiteFilter === 'system' ? 'is-active' : ''}`} onClick={() => setSuiteFilter('system')}>
                    {lang === 'zh' ? '系统' : 'System'}
                  </button>
                  <button type="button" className={`seg-btn ${suiteFilter === 'custom' ? 'is-active' : ''}`} onClick={() => setSuiteFilter('custom')}>
                    {lang === 'zh' ? '自定义' : 'Custom'}
                  </button>
                </div>
                <button type="button" className="btn-ghost" style={{ fontSize: 11.5, padding: '4px 9px' }} onClick={toggleAll}>
                  {selected.length === datasets.length ? (lang === 'zh' ? '清空' : 'Clear') : lang === 'zh' ? '全选' : 'All'}
                </button>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 8, maxHeight: 248, overflowY: 'auto', paddingRight: 4 }}>
              {visible.map((ds) => {
                const picked = selected.includes(ds.id);
                const isSys = ds.origin === 'system';
                return (
                  <div key={ds.id} className={`suite-pick-card ${picked ? 'is-picked' : ''}`} onClick={() => toggleSuite(ds.id)}>
                    <div className="custom-check">{picked && <CheckSvg />}</div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                        <span style={{ fontSize: 13, fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {ds.name}
                        </span>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                          <span className={`chip ${isSys ? 'chip-indigo' : 'chip-jade'}`} style={{ fontSize: 10.5 }}>
                            {isSys ? tr(lang, 'badgeSystem') : tr(lang, 'badgeCustom')}
                          </span>
                          <span className="mono" style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--ink-secondary)' }}>
                            {ds.case_count} {lang === 'zh' ? '题' : 'c'}
                          </span>
                        </div>
                      </div>
                      <div style={{ fontSize: 11.5, color: 'var(--ink-muted)', marginTop: 3, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {ds.description}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="grid-2" style={{ gap: 12 }}>
            <div>
              <span className="field-label">3. {lang === 'zh' ? '稳定性轮次 (pass^k)' : 'Repeat Rounds'}</span>
              <div style={{ display: 'flex', gap: 6 }}>
                {(
                  [
                    [1, lang === 'zh' ? '快速' : 'Fast'],
                    [3, lang === 'zh' ? '稳定' : 'Stable'],
                    [5, lang === 'zh' ? '门禁' : 'Gate'],
                  ] as Array<[number, string]>
                ).map(([k, sub]) => (
                  <button key={k} type="button" className={`option-pill-card ${repeatK === k ? 'is-active' : ''}`} onClick={() => setRepeatK(k)}>
                    <div className="mono" style={{ fontSize: 13, fontWeight: 650 }}>
                      k = {k}
                    </div>
                    <div style={{ fontSize: 11, color: 'var(--ink-muted)', marginTop: 1 }}>{sub}</div>
                  </button>
                ))}
              </div>
            </div>
            <div>
              <span className="field-label">4. {lang === 'zh' ? '裁判评分模式' : 'Grader Mode'}</span>
              <div style={{ display: 'flex', gap: 6 }}>
                <button type="button" className={`option-pill-card ${grader === 'rules' ? 'is-active' : ''}`} onClick={() => setGrader('rules')}>
                  <div style={{ fontSize: 12.5, fontWeight: 650 }}>{lang === 'zh' ? '规则硬门禁' : 'Rule Gates'}</div>
                  <div style={{ fontSize: 11, color: 'var(--ink-muted)', marginTop: 1 }}>Deterministic</div>
                </button>
                <button type="button" className={`option-pill-card ${grader === 'hybrid' ? 'is-active' : ''}`} onClick={() => setGrader('hybrid')}>
                  <div style={{ fontSize: 12.5, fontWeight: 650 }}>{lang === 'zh' ? '规则 + Judge' : 'Rules + Judge'}</div>
                  <div style={{ fontSize: 11, color: 'var(--ink-muted)', marginTop: 1 }}>Custom Rubric</div>
                </button>
              </div>
            </div>
          </div>

          {grader === 'hybrid' && judges.length > 0 && (
            <div>
              <span className="field-label">5. {lang === 'zh' ? '选择 LLM Judge 评分模板（可多选）' : 'Select LLM Judge Templates'}</span>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7 }}>
                {judges.map((j) => {
                  const picked = selectedJudges.includes(j.id);
                  return (
                    <button
                      key={j.id}
                      type="button"
                      className={picked ? 'chip chip-indigo' : 'chip'}
                      style={{ cursor: 'pointer', padding: '5px 10px', border: picked ? '1px solid var(--slate-indigo)' : '1px solid var(--border-soft)' }}
                      onClick={() =>
                        setSelectedJudges((prev) => (prev.includes(j.id) ? prev.filter((x) => x !== j.id) : [...prev, j.id]))
                      }
                    >
                      {picked ? '✓ ' : '+ '}
                      {j.name} ({j.score_type === 'numeric_1_5' ? '1-5' : 'Binary'})
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        <div style={{ padding: '14px 22px', borderTop: '1px solid var(--border-soft)', background: 'var(--bg-subtle)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <div style={{ fontSize: 12.5, color: 'var(--ink-secondary)' }}>
            {lang === 'zh' ? (
              <>
                已选 <strong className="mono">{pickedList.length}</strong> 套评测集 · 共 <strong className="mono">{totalCases * repeatK}</strong> 次执行 · 预计 <span className="mono">~{estSec}s</span>
              </>
            ) : (
              <>
                <strong className="mono">{pickedList.length}</strong> suites · <strong className="mono">{totalCases * repeatK}</strong> runs · est. <span className="mono">~{estSec}s</span>
              </>
            )}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button type="button" className="btn-ghost" onClick={onClose}>
              {lang === 'zh' ? '取消' : 'Cancel'}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={pickedList.length === 0 || !targetId}
              onClick={() => onLaunch(targetId, selected, repeatK, grader, grader === 'hybrid' ? selectedJudges : [])}
            >
              {lang === 'zh' ? `立即执行评测 (${totalCases} 题) →` : `Run Evaluation (${totalCases}) →`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
