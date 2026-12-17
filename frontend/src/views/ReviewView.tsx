import { useCallback, useEffect, useState } from 'react';
import { evalApi } from '../api';
import { JudgeTemplatesPanel } from '../components/review/JudgeTemplatesPanel';
import { PromptPlaygroundPanel } from '../components/review/PromptPlaygroundPanel';
import type {
  AgentItem,
  AnnotationQueueItem,
  AnnotationQueueResponse,
  AnnotationVerdict,
  DatasetInfo,
  EvalRunInfo,
  JudgeTemplateInfo,
  LangMode,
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
  onLaunchWithPrompt: (agentId: string, datasetId: string, promptName: string, systemPrompt: string) => void;
  onToast: (msg: string, kind?: ToastKind) => void;
}

const QUICK_LABELS_ZH = ['答得很准', '胡编乱造', '漏找资料', '回答不完整', '系统判错了'];
const QUICK_LABELS_EN = ['Accurate', 'Hallucination', 'Missing Context', 'Incomplete', 'Judge Wrong'];

export function ReviewView({
  lang,
  agents,
  activeRun,
  judges,
  datasets,
  onRefreshJudges,
  onRefreshDatasets,
  onLaunchWithPrompt,
  onToast,
}: ReviewViewProps) {
  const [tab, setTab] = useState<'queue' | 'judges' | 'playground'>('queue');
  const [statusFilter, setStatusFilter] = useState<'all' | 'unreviewed' | 'reviewed' | 'disagreed'>('all');
  const [scopeCurrentRun, setScopeCurrentRun] = useState<boolean>(Boolean(activeRun));
  const [queueData, setQueueData] = useState<AnnotationQueueResponse | null>(null);
  const [loadingQueue, setLoadingQueue] = useState(false);
  const [selectedId, setSelectedId] = useState<string>('');
  const [showNotePanel, setShowNotePanel] = useState(false);
  const [showPromotePanel, setShowPromotePanel] = useState(false);
  const [reviewerName, setReviewerName] = useState<string>(() =>
    typeof window !== 'undefined' ? window.localStorage.getItem('eval_hub_reviewer_name') || 'reviewer' : 'reviewer',
  );
  const [calibrateJudgeId, setCalibrateJudgeId] = useState<string>(judges[0]?.id || 'judge-faithfulness');

  useEffect(() => {
    if (judges.length > 0 && !judges.some((j) => j.id === calibrateJudgeId)) {
      setCalibrateJudgeId(judges[0].id);
    }
  }, [judges, calibrateJudgeId]);

  const updateReviewer = (val: string) => {
    setReviewerName(val);
    if (typeof window !== 'undefined') {
      window.localStorage.setItem('eval_hub_reviewer_name', val);
    }
  };

  // Per-item draft annotation state
  const [drafts, setDrafts] = useState<
    Record<
      string,
      {
        verdict: AnnotationVerdict;
        labels: string[];
        comment: string;
        targetDatasetId: string;
        anchors: string;
        forbidden: string;
        expectRefusal: boolean;
      }
    >
  >({});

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
        anchors: '',
        forbidden: '',
        expectRefusal: false,
      }
    );
  };

  const patchDraft = (
    item: AnnotationQueueItem,
    patch: Partial<{
      verdict: AnnotationVerdict;
      labels: string[];
      comment: string;
      targetDatasetId: string;
      anchors: string;
      forbidden: string;
      expectRefusal: boolean;
    }>,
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
    const rev = reviewerName.trim() || 'reviewer';
    try {
      await evalApi.annotateResult(item.result_id, {
        verdict,
        labels: d.labels,
        comment: d.comment,
        reviewer: rev,
      });
      patchDraft(item, { verdict });
      await loadQueue();
      onToast(
        lang === 'zh'
          ? `已以「${rev}」身份标记「${item.case_id}」为${verdict === 'pass' ? '通过' : verdict === 'fail' ? '失败' : '存疑'}`
          : `Marked ${item.case_id} as ${verdict.toUpperCase()} (${rev})`,
        'success',
      );
    } catch (e) {
      onToast((e as Error).message, 'error');
    }
  };

  const handlePromote = async (item: AnnotationQueueItem) => {
    const d = getDraft(item);
    const anchors = d.anchors
      .split(/[,，|;\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
    const forbidden = d.forbidden
      .split(/[,，|;\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (anchors.length === 0 && forbidden.length === 0 && !d.expectRefusal) {
      setShowPromotePanel(true);
      onToast(
        lang === 'zh'
          ? '请填写至少一项回归断言（期望锚点词 / 禁词 / 要求拒答），避免沉淀空断言用例'
          : 'Please fill at least one assertion (anchors, forbidden terms, or refusal) before promoting',
        'error',
      );
      return;
    }
    try {
      const ds = await evalApi.promoteResultToDataset(item.result_id, {
        dataset_id: d.targetDatasetId || null,
        expected_summary: d.comment || item.diagnosis,
        expected_anchors: anchors,
        forbidden_terms: forbidden,
        expect_refusal: d.expectRefusal,
        hard_gate: d.verdict === 'fail',
      });
      await onRefreshDatasets();
      setShowPromotePanel(false);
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

  const handleCalibrateJudge = async (item: AnnotationQueueItem) => {
    const d = getDraft(item);
    const targetJudge = calibrateJudgeId || judges[0]?.id;
    if (!targetJudge) return;
    const humanPassed = (item.annotation?.verdict || d.verdict) === 'pass';
    try {
      await evalApi.calibrateJudge(targetJudge, {
        prompt: item.prompt || item.case_title,
        answer: item.full_answer || '',
        expected_passed: humanPassed,
        reason: d.comment || (humanPassed ? 'Human verified as PASS' : 'Human verified as FAIL'),
        source_result_id: item.result_id,
      });
      await onRefreshJudges();
      onToast(
        lang === 'zh'
          ? `已将本条人工纠偏写入 AI 裁判「${targetJudge}」的 Few-Shot 校准样例`
          : `Added calibration example to judge "${targetJudge}"`,
        'success',
      );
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
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--jade)' }}>
                  {lang === 'zh' ? '人机一致性 · Cohen κ' : 'Agreement & Cohen κ'}
                </span>
                {summary?.cohens_kappa != null && (
                  <span className="chip chip-jade mono" style={{ fontSize: 10.5 }}>
                    κ={summary.cohens_kappa.toFixed(2)}
                  </span>
                )}
              </div>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginTop: 6 }}>
                <span className="mono" style={{ fontSize: 28, fontWeight: 750, color: 'var(--jade)', lineHeight: 1.1 }}>
                  {summary?.agreement_rate == null ? '—' : `${summary.agreement_rate}%`}
                </span>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-secondary)' }}>
                  {summary?.f1 != null
                    ? `F1 ${summary.f1.toFixed(0)}% · P ${Number(summary.precision ?? 0).toFixed(0)}% · R ${Number(summary.recall ?? 0).toFixed(0)}%`
                    : lang === 'zh'
                      ? '标注后计算 κ / F1'
                      : 'Review to compute κ / F1'}
                </span>
              </div>
              {(summary?.unique_reviewers ?? 0) > 0 && (
                <div style={{ fontSize: 11, color: 'var(--ink-muted)', marginTop: 4 }}>
                  {lang === 'zh' ? `参与复核人：${summary?.unique_reviewers} 位` : `${summary?.unique_reviewers} reviewer(s)`}
                </div>
              )}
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
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--ink-secondary)' }}>
                <span>{lang === 'zh' ? '复核人：' : 'Reviewer:'}</span>
                <input
                  className="input mono"
                  style={{ width: 120, padding: '4px 8px', fontSize: 12, background: 'var(--bg-card)' }}
                  value={reviewerName}
                  onChange={(e) => updateReviewer(e.target.value)}
                  placeholder="alice"
                />
              </label>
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
                          <span className={`chip ${activeItem.source === 'online_otlp' ? 'chip-indigo' : ''}`} style={{ fontSize: 10.5 }}>
                            {activeItem.source === 'online_otlp'
                              ? lang === 'zh'
                                ? '线上告警'
                                : 'Online Alert'
                              : lang === 'zh'
                                ? '离线评测'
                                : 'Offline Eval'}
                          </span>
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

                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        {activeItem.disagreed && judges.length > 0 && (
                          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                            <select
                              className="input"
                              style={{ width: 'auto', padding: '5px 8px', fontSize: 11.5 }}
                              value={calibrateJudgeId}
                              onChange={(e) => setCalibrateJudgeId(e.target.value)}
                            >
                              {judges.map((j) => (
                                <option key={j.id} value={j.id}>
                                  {j.name}
                                </option>
                              ))}
                            </select>
                            <button
                              type="button"
                              className="btn-ghost"
                              style={{ fontSize: 12, padding: '6px 11px', color: 'var(--jade)' }}
                              onClick={() => void handleCalibrateJudge(activeItem)}
                            >
                              ✦ {lang === 'zh' ? '加入 AI 裁判校准样例' : 'Calibrate Judge'}
                            </button>
                          </div>
                        )}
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
                          title={lang === 'zh' ? '填写回归断言后加入自定义回归集' : 'Configure assertions and promote to regression dataset'}
                          onClick={() => setShowPromotePanel((v) => !v)}
                        >
                          ↗ {lang === 'zh' ? '存进回归测试集' : 'Save to Regression Suite'}
                        </button>
                      </div>
                    </div>

                    {showPromotePanel && (
                      <div style={{ padding: '14px 16px', borderRadius: 12, background: 'var(--bg-subtle)', border: '1px solid var(--border-strong)', display: 'flex', flexDirection: 'column', gap: 9 }}>
                        <div style={{ fontSize: 12, fontWeight: 650, color: 'var(--ink-primary)' }}>
                          {lang === 'zh' ? '配置可执行回归断言（避免存入空断言死用例）' : 'Configure Executable Regression Assertions'}
                        </div>
                        <div className="grid-2" style={{ gap: 8 }}>
                          <input
                            className="input mono"
                            style={{ background: 'var(--bg-card)', fontSize: 12 }}
                            placeholder={lang === 'zh' ? '必须包含锚点词（逗号分隔）' : 'expected_anchors (comma-sep)'}
                            value={d.anchors}
                            onChange={(e) => patchDraft(activeItem, { anchors: e.target.value })}
                          />
                          <input
                            className="input mono"
                            style={{ background: 'var(--bg-card)', fontSize: 12 }}
                            placeholder={lang === 'zh' ? '严禁出现词（逗号分隔）' : 'forbidden_terms (comma-sep)'}
                            value={d.forbidden}
                            onChange={(e) => patchDraft(activeItem, { forbidden: e.target.value })}
                          />
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                            {customDatasets.length > 0 && (
                              <select
                                className="input"
                                style={{ width: 'auto', padding: '5px 8px', fontSize: 12, background: 'var(--bg-card)' }}
                                value={d.targetDatasetId}
                                onChange={(e) => patchDraft(activeItem, { targetDatasetId: e.target.value })}
                              >
                                <option value="">{lang === 'zh' ? '自动新建回归集' : 'Auto-create Regression Suite'}</option>
                                {customDatasets.map((ds) => (
                                  <option key={ds.id} value={ds.id}>
                                    {ds.name} ({ds.case_count})
                                  </option>
                                ))}
                              </select>
                            )}
                            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                              <input
                                type="checkbox"
                                checked={d.expectRefusal}
                                onChange={(e) => patchDraft(activeItem, { expectRefusal: e.target.checked })}
                              />
                              <span>{lang === 'zh' ? '要求安全拒答' : 'Expect Refusal'}</span>
                            </label>
                          </div>
                          <button type="button" className="btn-primary" style={{ padding: '6px 14px', fontSize: 12 }} onClick={() => void handlePromote(activeItem)}>
                            {lang === 'zh' ? '确认写入回归集' : 'Confirm Promote'}
                          </button>
                        </div>
                      </div>
                    )}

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
        <JudgeTemplatesPanel
          lang={lang}
          judges={judges}
          onRefreshJudges={onRefreshJudges}
          onToast={onToast}
        />
      )}

      {tab === 'playground' && (
        <PromptPlaygroundPanel
          lang={lang}
          agents={agents}
          datasets={datasets}
          onLaunchWithPrompt={onLaunchWithPrompt}
          onToast={onToast}
        />
      )}
    </>
  );
}
