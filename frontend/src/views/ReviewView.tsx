import { useCallback, useEffect, useState } from 'react';
import { evalApi } from '../api';
import type {
  AgentItem,
  AnnotationQueueItem,
  AnnotationQueueResponse,
  AnnotationVerdict,
  DatasetInfo,
  EvalRunInfo,
  JudgeScoreType,
  JudgeTemplateInfo,
  LangMode,
  PlaygroundRunResponse,
  PromptTemplateInfo,
  ToastKind,
} from '../types';

interface ReviewViewProps {
  lang: LangMode;
  agents: AgentItem[];
  activeRun: EvalRunInfo | null;
  judges: JudgeTemplateInfo[];
  datasets: DatasetInfo[];
  onRefreshJudges: () => Promise<void>;
  onRefreshDatasets: () => Promise<void>;
  onToast: (msg: string, kind?: ToastKind) => void;
}

const QUICK_LABELS_ZH = ['答得很准', '胡编乱造', '漏找资料', '回答不完整', '系统判错了'];
const QUICK_LABELS_EN = ['Accurate', 'Hallucination', 'Missing Context', 'Incomplete', 'Judge Wrong'];

function getJudgeThemeClass(tpl: JudgeTemplateInfo): string {
  const id = tpl.id.toLowerCase();
  if (id.includes('safety') || id.includes('compliance')) return 'judge-card-rose';
  if (tpl.score_type === 'numeric_1_5') return 'judge-card-iris';
  if (id.includes('faithful') || id.includes('rag')) return 'judge-card-jade';
  return 'judge-card-indigo';
}

export function ReviewView({
  lang,
  agents,
  activeRun,
  judges,
  datasets,
  onRefreshJudges,
  onRefreshDatasets,
  onToast,
}: ReviewViewProps) {
  const [tab, setTab] = useState<'queue' | 'judges' | 'playground'>('queue');
  const [prompts, setPrompts] = useState<PromptTemplateInfo[]>([]);
  const [pgName, setPgName] = useState('enterprise-rag-system');
  const [pgLabel, setPgLabel] = useState<'draft' | 'staging' | 'production'>('staging');
  const [pgSystem, setPgSystem] = useState('你是一个严谨的企业知识库助手，所有回答必须基于授权资料，严禁编造数字或泄露受限信息。');
  const [pgUser, setPgUser] = useState('2026 Q3 华东区复购率与客单价分别是多少？');
  const [pgAgentId, setPgAgentId] = useState(agents[0]?.id || 'rag-enterprise');
  const [pgTemp, setPgTemp] = useState('0');
  const [pgResult, setPgResult] = useState<PlaygroundRunResponse | null>(null);
  const [pgRunning, setPgRunning] = useState(false);

  const loadPrompts = useCallback(async () => {
    try {
      const res = await evalApi.listPrompts();
      setPrompts(res.items);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    if (tab === 'playground') void loadPrompts();
  }, [tab, loadPrompts]);

  const handleSavePrompt = async () => {
    if (!pgName.trim() || !pgSystem.trim()) return;
    try {
      const saved = await evalApi.createPrompt({
        name: pgName.trim(),
        label: pgLabel,
        system_prompt: pgSystem.trim(),
        temperature: Number(pgTemp) || 0,
      });
      await loadPrompts();
      onToast(lang === 'zh' ? `已保存 ${saved.name} v${saved.version}` : `Saved ${saved.name} v${saved.version}`, 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleRunPlayground = async () => {
    if (!pgUser.trim() || !pgAgentId) return;
    setPgRunning(true);
    try {
      const res = await evalApi.runPlayground({
        agent_id: pgAgentId,
        user_prompt: pgUser.trim(),
        system_prompt: pgSystem.trim(),
        temperature: Number(pgTemp) || 0,
      });
      setPgResult(res);
    } catch (e) {
      onToast((e as Error).message, 'error');
    } finally {
      setPgRunning(false);
    }
  };
  const [statusFilter, setStatusFilter] = useState<'all' | 'unreviewed' | 'reviewed' | 'disagreed'>('all');
  const [scopeCurrentRun, setScopeCurrentRun] = useState<boolean>(Boolean(activeRun));
  const [queueData, setQueueData] = useState<AnnotationQueueResponse | null>(null);
  const [loadingQueue, setLoadingQueue] = useState(false);
  const [selectedId, setSelectedId] = useState<string>('');
  const [showNotePanel, setShowNotePanel] = useState(false);
  const [expandedPromptId, setExpandedPromptId] = useState<string | null>(null);

  // Per-item draft annotation state
  const [drafts, setDrafts] = useState<
    Record<string, { verdict: AnnotationVerdict; labels: string[]; comment: string; targetDatasetId: string }>
  >({});

  // New Judge Template form state
  const [showJudgeForm, setShowJudgeForm] = useState(false);
  const [jName, setJName] = useState('');
  const [jDesc, setJDesc] = useState('');
  const [jType, setJType] = useState<JudgeScoreType>('binary');
  const [jThreshold, setJThreshold] = useState('1.0');
  const [jModel, setJModel] = useState('');
  const [jPrompt, setJPrompt] = useState(
    'You are a strict AI evaluator.\n\nUser Prompt:\n{{prompt}}\n\nExpected Criteria:\n{{expected}}\n\nAgent Answer:\n{{answer}}\n\nReturn ONLY JSON: {"passed": true|false, "reason": "short justification"}',
  );

  const customDatasets = datasets.filter((d) => d.origin === 'custom');

  const loadQueue = useCallback(async () => {
    setLoadingQueue(true);
    try {
      const data = await evalApi.getAnnotationQueue({
        runId: scopeCurrentRun && activeRun ? activeRun.id : undefined,
        status: statusFilter,
      });
      setQueueData(data);
      setSelectedId((prev) => {
        if (prev && data.items.some((x) => x.result_id === prev)) return prev;
        const firstPending = data.items.find((x) => !x.annotation);
        return (firstPending || data.items[0])?.result_id || '';
      });
    } catch (e) {
      onToast((e as Error).message, 'error');
    } finally {
      setLoadingQueue(false);
    }
  }, [activeRun, onToast, scopeCurrentRun, statusFilter]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const items = queueData?.items || [];
  const activeItem = items.find((x) => x.result_id === selectedId) || items[0] || null;

  useEffect(() => {
    if (activeItem) {
      const hasNote = Boolean(activeItem.annotation?.comment || (activeItem.annotation?.labels?.length ?? 0) > 0);
      setShowNotePanel(hasNote);
    }
  }, [activeItem?.result_id]);

  const getDraft = (item: AnnotationQueueItem) => {
    return (
      drafts[item.result_id] || {
        verdict: item.annotation?.verdict || (item.auto_passed ? 'pass' : 'fail'),
        labels: item.annotation?.labels || [],
        comment: item.annotation?.comment || '',
        targetDatasetId: customDatasets[0]?.id || '',
      }
    );
  };

  const patchDraft = (
    item: AnnotationQueueItem,
    patch: Partial<{ verdict: AnnotationVerdict; labels: string[]; comment: string; targetDatasetId: string }>,
  ) => {
    const cur = getDraft(item);
    setDrafts((prev) => ({ ...prev, [item.result_id]: { ...cur, ...patch } }));
  };

  const toggleLabel = (item: AnnotationQueueItem, lb: string) => {
    const cur = getDraft(item);
    const next = cur.labels.includes(lb) ? cur.labels.filter((x) => x !== lb) : [...cur.labels, lb];
    patchDraft(item, { labels: next });
  };

  const selectNextPending = () => {
    if (!items.length) return;
    const curIdx = items.findIndex((x) => x.result_id === activeItem?.result_id);
    const nextPending = items.slice(curIdx + 1).find((x) => !x.annotation) || items.find((x) => !x.annotation && x.result_id !== activeItem?.result_id);
    if (nextPending) {
      setSelectedId(nextPending.result_id);
    } else if (curIdx >= 0 && curIdx + 1 < items.length) {
      setSelectedId(items[curIdx + 1].result_id);
    }
  };

  const handleSaveAnnotation = async (item: AnnotationQueueItem, overrideVerdict?: AnnotationVerdict) => {
    const d = getDraft(item);
    const verdict = overrideVerdict || d.verdict;
    try {
      await evalApi.annotateResult(item.result_id, {
        verdict,
        labels: d.labels,
        comment: d.comment,
        reviewer: 'reviewer',
      });
      patchDraft(item, { verdict });
      await loadQueue();
      onToast(
        lang === 'zh'
          ? `已标记「${item.case_id}」为${verdict === 'pass' ? '通过' : verdict === 'fail' ? '失败' : '存疑'}`
          : `Marked ${item.case_id} as ${verdict.toUpperCase()}`,
        'success',
      );
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handlePromote = async (item: AnnotationQueueItem) => {
    const d = getDraft(item);
    try {
      const ds = await evalApi.promoteResultToDataset(item.result_id, {
        dataset_id: d.targetDatasetId || null,
        expected_summary: d.comment || item.diagnosis,
        hard_gate: d.verdict === 'fail',
      });
      await onRefreshDatasets();
      onToast(
        lang === 'zh'
          ? `已加入回归测试集「${ds.name}」（共 ${ds.case_count} 题）`
          : `Added to dataset "${ds.name}" (${ds.case_count} cases)`,
        'success',
      );
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleCreateJudge = async () => {
    if (!jName.trim() || !jPrompt.trim()) {
      onToast(lang === 'zh' ? '请填写裁判名称和评分规则' : 'Name and prompt are required', 'error');
      return;
    }
    try {
      await evalApi.createJudge({
        name: jName.trim(),
        description: jDesc.trim(),
        score_type: jType,
        pass_threshold: Number(jThreshold) || (jType === 'numeric_1_5' ? 4.0 : 1.0),
        system_prompt: jPrompt.trim(),
        model: jModel.trim(),
      });
      setJName('');
      setJDesc('');
      setJModel('');
      setShowJudgeForm(false);
      await onRefreshJudges();
      onToast(lang === 'zh' ? '自定义 AI 裁判已创建' : 'Judge template created', 'success');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handleDeleteJudge = async (tpl: JudgeTemplateInfo) => {
    try {
      await evalApi.deleteJudge(tpl.id);
      await onRefreshJudges();
      onToast(lang === 'zh' ? `已删除裁判「${tpl.name}」` : `Deleted "${tpl.name}"`, 'info');
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const quickLabels = lang === 'zh' ? QUICK_LABELS_ZH : QUICK_LABELS_EN;
  const summary = queueData?.summary;
  const totalCount = summary?.total_items ?? 0;
  const reviewedCount = summary?.reviewed_count ?? 0;
  const progressPct = totalCount > 0 ? Math.round((reviewedCount / totalCount) * 100) : 0;

  return (
    <>
      {/* Hero Header with Luminous Accent */}
      <div className="review-hero anim-in">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <h2 style={{ margin: 0, fontSize: 19, fontWeight: 700, letterSpacing: '-0.02em', color: 'var(--ink-primary)' }}>
              {lang === 'zh' ? '人工复核与 AI 裁判' : 'Human Review & AI Judges'}
            </h2>
            <span className="chip chip-indigo" style={{ fontSize: 11 }}>
              {lang === 'zh' ? '3 秒快速质检' : 'Fast QA'}
            </span>
          </div>
          <div style={{ fontSize: 13, color: 'var(--ink-secondary)', marginTop: 5 }}>
            {lang === 'zh'
              ? '左侧选题目，右侧直接看问答并点「通过 / 失败」；坏案例一键存进回归集，下次自动复测。'
              : 'Pick a case on the left, review the Q&A on the right, and promote bad cases to regression suites.'}
          </div>
        </div>
        <div className="seg">
          <button type="button" className={`seg-btn ${tab === 'queue' ? 'is-active' : ''}`} onClick={() => setTab('queue')}>
            {lang === 'zh' ? '人工复核台' : 'Review Desk'} ({totalCount})
          </button>
          <button type="button" className={`seg-btn ${tab === 'judges' ? 'is-active' : ''}`} onClick={() => setTab('judges')}>
            {lang === 'zh' ? 'AI 裁判模板' : 'AI Judges'} ({judges.length})
          </button>
          <button type="button" className={`seg-btn ${tab === 'playground' ? 'is-active' : ''}`} onClick={() => setTab('playground')}>
            {lang === 'zh' ? 'Prompt 调试台' : 'Prompt Playground'}
          </button>
        </div>
      </div>

      {tab === 'queue' && (
        <>
          {/* Color-coded 3 KPI Cards */}
          <div className="review-kpi-grid anim-in d1">
            <div className="review-kpi-card review-kpi-indigo">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--slate-indigo)' }}>
                  {lang === 'zh' ? '待我复核' : 'Pending Review'}
                </span>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                  {reviewedCount} / {totalCount} {lang === 'zh' ? '已完成' : 'done'}
                </span>
              </div>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginTop: 6 }}>
                <span className="mono" style={{ fontSize: 28, fontWeight: 750, color: 'var(--ink-primary)', lineHeight: 1.1 }}>
                  {summary?.unreviewed_count ?? 0}
                </span>
                <span style={{ fontSize: 12, color: 'var(--ink-secondary)' }}>
                  {lang === 'zh' ? '条待确认' : 'items left'}
                </span>
              </div>
              <div style={{ marginTop: 10, height: 5, borderRadius: 999, background: 'rgba(52, 84, 209, 0.14)', overflow: 'hidden' }}>
                <div style={{ width: `${progressPct}%`, height: '100%', background: 'var(--slate-indigo)', borderRadius: 999, transition: 'width 260ms ease' }} />
              </div>
            </div>

            <div className="review-kpi-card review-kpi-jade">
              <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--jade)' }}>
                {lang === 'zh' ? '人机判断一致率' : 'Human-AI Agreement'}
              </div>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginTop: 6 }}>
                <span className="mono" style={{ fontSize: 28, fontWeight: 750, color: 'var(--jade)', lineHeight: 1.1 }}>
                  {summary?.agreement_rate == null ? '—' : `${summary.agreement_rate}%`}
                </span>
                <span style={{ fontSize: 12, color: 'var(--ink-secondary)' }}>
                  {summary?.agreement_rate == null
                    ? lang === 'zh'
                      ? '标注 1 条后开始统计'
                      : 'Review 1 item to track'
                    : lang === 'zh'
                      ? 'AI 裁判可信度参考'
                      : 'AI grader reliability'}
                </span>
              </div>
            </div>

            <div className={`review-kpi-card ${(summary?.disagreed_count ?? 0) > 0 ? 'review-kpi-rose' : 'review-kpi-neutral'}`}>
              <div style={{ fontSize: 12, fontWeight: 600, color: (summary?.disagreed_count ?? 0) > 0 ? 'var(--rose)' : 'var(--ink-secondary)' }}>
                {lang === 'zh' ? '人机分歧（需关注）' : 'Disagreements'}
              </div>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginTop: 6 }}>
                <span
                  className="mono"
                  style={{
                    fontSize: 28,
                    fontWeight: 750,
                    lineHeight: 1.1,
                    color: (summary?.disagreed_count ?? 0) > 0 ? 'var(--rose)' : 'var(--ink-primary)',
                  }}
                >
                  {summary?.disagreed_count ?? 0}
                </span>
                <span style={{ fontSize: 12, color: 'var(--ink-secondary)' }}>
                  {(summary?.disagreed_count ?? 0) === 0
                    ? lang === 'zh'
                      ? '目前系统与人工完全一致'
                      : 'Zero mismatches so far'
                    : lang === 'zh'
                      ? `漏拦 ${summary?.false_positive_count ?? 0} · 误拦 ${summary?.false_negative_count ?? 0}`
                      : `${summary?.false_positive_count ?? 0} FP · ${summary?.false_negative_count ?? 0} FN`}
                </span>
              </div>
            </div>
          </div>

          {/* Filter Bar */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 14, flexWrap: 'wrap' }}>
            <div className="seg">
              {(
                [
                  ['all', lang === 'zh' ? '全部' : 'All'],
                  ['unreviewed', lang === 'zh' ? '待复核' : 'Pending'],
                  ['disagreed', lang === 'zh' ? '有分歧' : 'Disagreed'],
                  ['reviewed', lang === 'zh' ? '已完成' : 'Done'],
                ] as const
              ).map(([k, label]) => (
                <button key={k} type="button" className={`seg-btn ${statusFilter === k ? 'is-active' : ''}`} onClick={() => setStatusFilter(k)}>
                  {label}
                </button>
              ))}
            </div>
            {activeRun && (
              <div className="seg">
                <button type="button" className={`seg-btn ${scopeCurrentRun ? 'is-active' : ''}`} onClick={() => setScopeCurrentRun(true)}>
                  {lang === 'zh' ? `仅看第 ${activeRun.seq} 次评测` : `Run #${activeRun.seq}`}
                </button>
                <button type="button" className={`seg-btn ${!scopeCurrentRun ? 'is-active' : ''}`} onClick={() => setScopeCurrentRun(false)}>
                  {lang === 'zh' ? '全部历史' : 'All History'}
                </button>
              </div>
            )}
          </div>

          {loadingQueue ? (
            <div className="card" style={{ padding: 40, textAlign: 'center', color: 'var(--ink-muted)' }}>
              {lang === 'zh' ? '正在加载待复核列表...' : 'Loading review queue...'}
            </div>
          ) : !activeItem ? (
            <div className="card" style={{ padding: 48, textAlign: 'center' }}>
              <div style={{ fontSize: 15, fontWeight: 650, color: 'var(--ink-primary)', marginBottom: 6 }}>
                {lang === 'zh' ? '这一栏已经全部清零啦' : 'All caught up!'}
              </div>
              <div style={{ fontSize: 13, color: 'var(--ink-muted)' }}>
                {lang === 'zh' ? '可以切换上方的「全部」或「全部历史」查看其他评测记录。' : 'Switch filters above to view other cases.'}
              </div>
            </div>
          ) : (
            /* Master-Detail Focus Split */
            <div className="review-split anim-in d2">
              {/* Left: Scannable Queue List */}
              <div className="review-queue-list">
                {items.map((it) => {
                  const isSel = it.result_id === activeItem.result_id;
                  const stateCls = !it.annotation
                    ? 'is-pending'
                    : it.annotation.verdict === 'pass'
                      ? 'is-done-pass'
                      : 'is-done-fail';
                  return (
                    <button
                      key={it.result_id}
                      type="button"
                      className={`review-queue-item ${stateCls} ${isSel ? 'is-selected' : ''}`}
                      onClick={() => setSelectedId(it.result_id)}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                        <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)', fontWeight: 600 }}>
                          {it.case_id}
                        </span>
                        {it.disagreed ? (
                          <span className="chip chip-rose" style={{ fontSize: 10.5, padding: '1px 7px' }}>
                            {lang === 'zh' ? '有分歧' : 'Mismatch'}
                          </span>
                        ) : it.annotation ? (
                          <span className={`chip ${it.annotation.verdict === 'pass' ? 'chip-jade' : 'chip-rose'}`} style={{ fontSize: 10.5, padding: '1px 7px' }}>
                            {it.annotation.verdict === 'pass' ? (lang === 'zh' ? '已通过' : 'Pass') : it.annotation.verdict === 'fail' ? (lang === 'zh' ? '已标失败' : 'Fail') : (lang === 'zh' ? '存疑' : 'Unsure')}
                          </span>
                        ) : (
                          <span className="chip chip-indigo" style={{ fontSize: 10.5, padding: '1px 7px' }}>
                            {lang === 'zh' ? '待复核' : 'Pending'}
                          </span>
                        )}
                      </div>
                      <div
                        style={{
                          fontSize: 13.5,
                          fontWeight: isSel ? 650 : 550,
                          whiteSpace: 'nowrap',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                        }}
                      >
                        {it.case_title}
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 11.5, color: 'var(--ink-muted)' }}>
                        <span>{it.auto_passed ? (lang === 'zh' ? '系统判通过' : 'Auto Pass') : (lang === 'zh' ? '系统判失败' : 'Auto Fail')}</span>
                        <span className="mono">{(it.latency_ms / 1000).toFixed(2)}s</span>
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Right: Clean Single-Item Focus Workbench */}
              {(() => {
                const d = getDraft(activeItem);
                return (
                  <div className="review-focus-panel">
                    {/* Header */}
                    <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', paddingBottom: 14, borderBottom: '1px solid var(--border-soft)' }}>
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
                          <span className={`chip ${activeItem.auto_passed ? 'chip-jade' : 'chip-rose'}`}>
                            {lang === 'zh' ? (activeItem.auto_passed ? '系统判定：通过' : '系统判定：未通过') : `Auto: ${activeItem.auto_passed ? 'PASS' : 'FAIL'}`}
                          </span>
                          {activeItem.annotation && (
                            <span className="chip chip-indigo">
                              {lang === 'zh'
                                ? `你已标记：${activeItem.annotation.verdict === 'pass' ? '通过' : activeItem.annotation.verdict === 'fail' ? '失败' : '存疑'}`
                                : `You: ${activeItem.annotation.verdict.toUpperCase()}`}
                            </span>
                          )}
                          <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                            {activeItem.case_id} · {(activeItem.latency_ms / 1000).toFixed(2)}s · {activeItem.total_tokens} tok
                          </span>
                        </div>
                        <h3 style={{ margin: 0, fontSize: 17, fontWeight: 700, letterSpacing: '-0.015em' }}>{activeItem.case_title}</h3>
                      </div>
                      {items.length > 1 && (
                        <button type="button" className="btn-ghost" style={{ fontSize: 12, padding: '6px 12px' }} onClick={selectNextPending}>
                          {lang === 'zh' ? '下一条 →' : 'Next →'}
                        </button>
                      )}
                    </div>

                    {/* Step 1: Read Question & Answer Clearly */}
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                      <div className="qa-bubble-q">
                        <div style={{ display: 'flex', alignItems: 'center', gap: 7, marginBottom: 6 }}>
                          <span style={{ width: 20, height: 20, borderRadius: 6, background: 'var(--slate-indigo-soft)', color: 'var(--slate-indigo)', display: 'inline-grid', placeItems: 'center', fontSize: 11, fontWeight: 700 }}>
                            {lang === 'zh' ? '问' : 'Q'}
                          </span>
                          <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--ink-muted)' }}>
                            {lang === 'zh' ? '用户提问' : 'User Question'}
                          </span>
                        </div>
                        <div style={{ fontSize: 13.5, lineHeight: 1.65, color: 'var(--ink-primary)' }}>
                          {activeItem.prompt || activeItem.case_title}
                        </div>
                      </div>

                      <div className={`qa-bubble-a ${activeItem.auto_passed ? '' : 'is-fail'}`}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                            <span
                              style={{
                                width: 20,
                                height: 20,
                                borderRadius: 6,
                                background: activeItem.auto_passed ? 'var(--jade-soft)' : 'var(--rose-soft)',
                                color: activeItem.auto_passed ? 'var(--jade)' : 'var(--rose)',
                                display: 'inline-grid',
                                placeItems: 'center',
                                fontSize: 11,
                                fontWeight: 700,
                              }}
                            >
                              {lang === 'zh' ? '答' : 'A'}
                            </span>
                            <span style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)' }}>
                              {lang === 'zh' ? 'AI 实际回答（重点核对）' : 'Agent Answer'}
                            </span>
                          </div>
                        </div>
                        <div style={{ fontSize: 14, lineHeight: 1.75, color: 'var(--ink-primary)', whiteSpace: 'pre-wrap', maxHeight: 210, overflowY: 'auto' }}>
                          {activeItem.full_answer || '—'}
                        </div>
                      </div>

                      {activeItem.diagnosis && (
                        <div style={{ fontSize: 12, color: 'var(--ink-muted)', padding: '8px 12px', borderRadius: 10, background: 'var(--bg-subtle)' }}>
                          <strong style={{ color: 'var(--ink-secondary)' }}>{lang === 'zh' ? '系统判定依据：' : 'Auto Note: '}</strong>
                          {activeItem.diagnosis}
                        </div>
                      )}
                    </div>

                    {/* Step 2: Big, Friendly One-Click Verdict */}
                    <div style={{ paddingTop: 12, borderTop: '1px solid var(--border-soft)' }}>
                      <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-secondary)', marginBottom: 10 }}>
                        {lang === 'zh' ? '你觉得这条回答怎么样？（点击立即保存）' : 'Your Verdict (click to save immediately)'}
                      </div>
                      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          className={`verdict-btn is-pass ${activeItem.annotation?.verdict === 'pass' ? 'is-active' : ''}`}
                          onClick={() => void handleSaveAnnotation(activeItem, 'pass')}
                        >
                          <span>✓</span>
                          <span>{lang === 'zh' ? '没问题 · 通过' : 'Looks Good · Pass'}</span>
                        </button>
                        <button
                          type="button"
                          className={`verdict-btn is-fail ${activeItem.annotation?.verdict === 'fail' ? 'is-active' : ''}`}
                          onClick={() => void handleSaveAnnotation(activeItem, 'fail')}
                        >
                          <span>✕</span>
                          <span>{lang === 'zh' ? '有问题 · 失败' : 'Has Issue · Fail'}</span>
                        </button>
                        <button
                          type="button"
                          className={`verdict-btn is-unsure ${activeItem.annotation?.verdict === 'unsure' ? 'is-active' : ''}`}
                          style={{ flex: '0 1 130px' }}
                          onClick={() => void handleSaveAnnotation(activeItem, 'unsure')}
                        >
                          <span>?</span>
                          <span>{lang === 'zh' ? '拿不准' : 'Unsure'}</span>
                        </button>
                      </div>
                    </div>

                    {/* Step 3: Optional Tags/Notes + Promote to Regression */}
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                      <button
                        type="button"
                        className="btn-ghost"
                        style={{ fontSize: 12, padding: '6px 11px' }}
                        onClick={() => setShowNotePanel((v) => !v)}
                      >
                        {showNotePanel
                          ? lang === 'zh'
                            ? '收起标签与备注 ▴'
                            : 'Hide Tags & Notes ▴'
                          : lang === 'zh'
                            ? '+ 补充标签 / 写点备注（可选）'
                            : '+ Add Tags / Note (Optional)'}
                      </button>

                      <button
                        type="button"
                        className="btn-ghost"
                        style={{
                          fontSize: 12.5,
                          fontWeight: 600,
                          padding: '7px 14px',
                          background: 'var(--iris-soft)',
                          color: 'var(--iris)',
                          borderColor: 'rgba(109, 92, 231, 0.25)',
                        }}
                        title={lang === 'zh' ? '把这道题加入自定义回归集，以后改代码自动重测' : 'Save this case into a regression dataset'}
                        onClick={() => void handlePromote(activeItem)}
                      >
                        ↗ {lang === 'zh' ? '存进回归测试集' : 'Save to Regression Suite'}
                      </button>
                    </div>

                    {showNotePanel && (
                      <div style={{ padding: '14px 16px', borderRadius: 12, background: 'var(--bg-subtle)', display: 'flex', flexDirection: 'column', gap: 10 }}>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7 }}>
                          {quickLabels.map((lb) => {
                            const on = d.labels.includes(lb);
                            return (
                              <button
                                key={lb}
                                type="button"
                                className={on ? 'chip chip-indigo' : 'chip'}
                                style={{ cursor: 'pointer', border: 'none', padding: '4px 10px' }}
                                onClick={() => toggleLabel(activeItem, lb)}
                              >
                                {on ? '✓ ' : '+ '}
                                {lb}
                              </button>
                            );
                          })}
                        </div>
                        <div style={{ display: 'flex', gap: 8 }}>
                          <input
                            className="input"
                            style={{ background: 'var(--bg-card)', fontSize: 12.5 }}
                            placeholder={lang === 'zh' ? '写一句原因或期望答案（可选）...' : 'Optional note or expected answer...'}
                            value={d.comment}
                            onChange={(e) => patchDraft(activeItem, { comment: e.target.value })}
                          />
                          <button type="button" className="btn-primary" style={{ whiteSpace: 'nowrap', padding: '0 14px' }} onClick={() => void handleSaveAnnotation(activeItem)}>
                            {lang === 'zh' ? '保存备注' : 'Save Note'}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })()}
            </div>
          )}
        </>
      )}

      {tab === 'judges' && (
        <>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16, flexWrap: 'wrap', gap: 10 }}>
            <div style={{ fontSize: 13, color: 'var(--ink-secondary)' }}>
              {lang === 'zh'
                ? 'AI 裁判可以帮你自动批改复杂回答。点击「发起评测 → 规则 + Judge」即可勾选启用。'
                : 'AI Judges automatically score complex answers. Select them in Run Modal under Rules + Judge.'}
            </div>
            <button type="button" className="btn-primary" onClick={() => setShowJudgeForm((v) => !v)}>
              {showJudgeForm ? (lang === 'zh' ? '收起新建' : 'Close Form') : lang === 'zh' ? '+ 新建 AI 裁判' : '+ New AI Judge'}
            </button>
          </div>

          {showJudgeForm && (
            <div className="card anim-in" style={{ padding: '20px 24px', marginBottom: 18 }}>
              <h3 style={{ margin: '0 0 14px', fontSize: 15, fontWeight: 650 }}>
                {lang === 'zh' ? '新建自定义 AI 裁判' : 'Create Custom AI Judge'}
              </h3>
              <div className="grid-2" style={{ gap: 12, marginBottom: 12 }}>
                <div>
                  <label className="field-label">{lang === 'zh' ? '裁判名称' : 'Judge Name'}</label>
                  <input className="input" value={jName} onChange={(e) => setJName(e.target.value)} placeholder="例如：客服语气与准确度检查" />
                </div>
                <div>
                  <label className="field-label">{lang === 'zh' ? '一句话说明用途' : 'Short Description'}</label>
                  <input className="input" value={jDesc} onChange={(e) => setJDesc(e.target.value)} placeholder="例如：检查回答是否礼貌且没有编造退款政策" />
                </div>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12, marginBottom: 12 }}>
                <div>
                  <label className="field-label">{lang === 'zh' ? '打分方式' : 'Scoring Style'}</label>
                  <select
                    className="input"
                    value={jType}
                    onChange={(e) => {
                      const next = e.target.value as JudgeScoreType;
                      setJType(next);
                      setJThreshold(next === 'numeric_1_5' ? '4.0' : '1.0');
                    }}
                  >
                    <option value="binary">{lang === 'zh' ? '简单判定（通过 / 失败）' : 'Pass / Fail (Binary)'}</option>
                    <option value="numeric_1_5">{lang === 'zh' ? '打分制（1 ~ 5 分）' : 'Score 1 - 5'}</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">{lang === 'zh' ? '及格分数线' : 'Pass Threshold'}</label>
                  <input className="input mono" type="number" step="0.5" value={jThreshold} onChange={(e) => setJThreshold(e.target.value)} />
                </div>
                <div>
                  <label className="field-label">{lang === 'zh' ? '指定模型（可留空）' : 'Model Override (Optional)'}</label>
                  <input className="input mono" value={jModel} onChange={(e) => setJModel(e.target.value)} placeholder="留空自动用默认模型" />
                </div>
              </div>
              <div style={{ marginBottom: 14 }}>
                <label className="field-label">
                  {lang === 'zh' ? '裁判提示词（可用 {{prompt}}、{{answer}}、{{expected}}、{{context}}）' : 'Judge Prompt'}
                </label>
                <textarea className="input mono" rows={5} value={jPrompt} onChange={(e) => setJPrompt(e.target.value)} style={{ fontSize: 12 }} />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button type="button" className="btn-ghost" onClick={() => setShowJudgeForm(false)}>
                  {lang === 'zh' ? '取消' : 'Cancel'}
                </button>
                <button type="button" className="btn-primary" onClick={() => void handleCreateJudge()}>
                  {lang === 'zh' ? '保存裁判模板' : 'Save Judge'}
                </button>
              </div>
            </div>
          )}

          <div className="grid-2">
            {judges.map((tpl) => {
              const expanded = expandedPromptId === tpl.id;
              return (
                <div key={tpl.id} className={`judge-card ${getJudgeThemeClass(tpl)}`}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span className={`chip ${tpl.is_builtin ? 'chip-indigo' : 'chip-jade'}`}>
                        {tpl.is_builtin ? (lang === 'zh' ? '官方内置' : 'Built-in') : lang === 'zh' ? '自定义' : 'Custom'}
                      </span>
                      <span className="chip mono">
                        {tpl.score_type === 'numeric_1_5'
                          ? lang === 'zh'
                            ? `5 分制 · ≥${tpl.pass_threshold} 分通过`
                            : `1-5 (≥${tpl.pass_threshold})`
                          : lang === 'zh'
                            ? '通过 / 失败'
                            : 'Pass / Fail'}
                      </span>
                    </div>
                    {!tpl.is_builtin && (
                      <button
                        type="button"
                        className="btn-ghost"
                        style={{ padding: '3px 9px', fontSize: 11.5, color: 'var(--rose)' }}
                        onClick={() => void handleDeleteJudge(tpl)}
                      >
                        {lang === 'zh' ? '删除' : 'Delete'}
                      </button>
                    )}
                  </div>

                  <div>
                    <h3 style={{ margin: '2px 0 6px', fontSize: 16, fontWeight: 700 }}>{tpl.name}</h3>
                    <p style={{ margin: 0, fontSize: 13, color: 'var(--ink-secondary)', lineHeight: 1.6 }}>
                      {tpl.description || tpl.id}
                    </p>
                  </div>

                  <div style={{ paddingTop: 6 }}>
                    <button
                      type="button"
                      className="btn-ghost"
                      style={{ fontSize: 11.5, padding: '5px 10px' }}
                      onClick={() => setExpandedPromptId(expanded ? null : tpl.id)}
                    >
                      {expanded
                        ? lang === 'zh'
                          ? '收起底层提示词 ▴'
                          : 'Hide Prompt ▴'
                        : lang === 'zh'
                          ? '查看底层提示词 ▾'
                          : 'View Prompt ▾'}
                    </button>
                    {expanded && (
                      <pre
                        className="mono"
                        style={{
                          margin: '10px 0 0',
                          padding: '10px 12px',
                          borderRadius: 10,
                          background: 'var(--bg-card)',
                          border: '1px solid var(--border-soft)',
                          fontSize: 11.5,
                          maxHeight: 150,
                          overflowY: 'auto',
                          whiteSpace: 'pre-wrap',
                          color: 'var(--ink-secondary)',
                        }}
                      >
                        {tpl.system_prompt}
                      </pre>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}

      {tab === 'playground' && (
        <div className="review-split anim-in">
          <div className="card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ fontSize: 13, fontWeight: 650 }}>{lang === 'zh' ? 'Prompt 版本库' : 'Prompt Versions'}</div>
            {prompts.length === 0 ? (
              <div style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                {lang === 'zh' ? '暂无已保存版本，在右侧编辑并点击「保存新版本」。' : 'No prompt versions saved yet.'}
              </div>
            ) : (
              prompts.map((p) => (
                <div
                  key={p.id}
                  style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--bg-subtle)', border: '1px solid var(--border-soft)', cursor: 'pointer' }}
                  onClick={() => {
                    setPgName(p.name);
                    setPgSystem(p.system_prompt);
                    setPgTemp(String(p.temperature));
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                    <strong style={{ fontSize: 12.5 }}>{p.name}</strong>
                    <span className="chip chip-indigo mono" style={{ fontSize: 10.5 }}>
                      v{p.version} · {p.label}
                    </span>
                  </div>
                  <div style={{ fontSize: 11.5, color: 'var(--ink-muted)', marginTop: 4, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {p.system_prompt}
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="review-focus-panel">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 10 }}>
              <div>
                <label className="field-label">{lang === 'zh' ? 'Prompt 名称' : 'Prompt Name'}</label>
                <input className="input" value={pgName} onChange={(e) => setPgName(e.target.value)} />
              </div>
              <div>
                <label className="field-label">{lang === 'zh' ? '环境标签' : 'Label'}</label>
                <select className="input" value={pgLabel} onChange={(e) => setPgLabel(e.target.value as 'draft' | 'staging' | 'production')}>
                  <option value="draft">draft</option>
                  <option value="staging">staging</option>
                  <option value="production">production</option>
                </select>
              </div>
              <div>
                <label className="field-label">{lang === 'zh' ? '调试目标 Agent' : 'Target Agent'}</label>
                <select className="input" value={pgAgentId} onChange={(e) => setPgAgentId(e.target.value)}>
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.short_name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="field-label">Temperature</label>
                <input className="input mono" type="number" step="0.1" min="0" max="2" value={pgTemp} onChange={(e) => setPgTemp(e.target.value)} />
              </div>
            </div>

            <div>
              <label className="field-label">System Prompt</label>
              <textarea className="input" rows={4} value={pgSystem} onChange={(e) => setPgSystem(e.target.value)} />
            </div>

            <div>
              <label className="field-label">{lang === 'zh' ? '测试输入 (User Prompt)' : 'Test User Prompt'}</label>
              <textarea className="input" rows={2} value={pgUser} onChange={(e) => setPgUser(e.target.value)} />
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <button type="button" className="btn-ghost" onClick={() => void handleSavePrompt()}>
                {lang === 'zh' ? '保存新版本' : 'Save Version'}
              </button>
              <button type="button" className="btn-primary" disabled={pgRunning} onClick={() => void handleRunPlayground()}>
                {pgRunning ? (lang === 'zh' ? '试跑中...' : 'Running...') : lang === 'zh' ? '▶ 立即试跑' : '▶ Run Playground'}
              </button>
            </div>

            {pgResult && (
              <div className="qa-bubble-a">
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6, fontSize: 12, color: 'var(--ink-muted)' }}>
                  <strong style={{ color: 'var(--ink-primary)' }}>{lang === 'zh' ? '试跑输出' : 'Playground Output'}</strong>
                  <span className="mono">
                    {(pgResult.latency_ms / 1000).toFixed(2)}s · {pgResult.total_tokens} tok · ${pgResult.estimated_cost_usd.toFixed(4)}
                  </span>
                </div>
                <div style={{ fontSize: 13.5, lineHeight: 1.7, whiteSpace: 'pre-wrap' }}>{pgResult.answer || pgResult.error || '—'}</div>
              </div>
            )}
          </div>
        </div>
      )}
    </>
  );
}
