import { useCallback, useEffect, useRef, useState } from 'react';
import { evalApi, getAuthToken, setApiProjectId, setOnAuthRequired } from './api';
import { AgentModal } from './components/AgentModal';
import { AuthGateModal } from './components/AuthGateModal';
import { ImportModal } from './components/ImportModal';
import { RunModal } from './components/RunModal';
import { Sidebar } from './components/Sidebar';
import { SuiteModal } from './components/SuiteModal';
import { Toast } from './components/Toast';
import { Topbar } from './components/Topbar';
import { TraceSheet } from './components/TraceSheet';
import type {
  AgentItem,
  DatasetInfo,
  DiagnoseResponse,
  EvalResultRecord,
  EvalRunInfo,
  JudgeTemplateInfo,
  LangMode,
  ProjectInfo,
  RunDiffResponse,
  ThemeMode,
  ToastKind,
  UserRole,
  ViewKey,
} from './types';
import { AgentsView } from './views/AgentsView';
import { CompareView } from './views/CompareView';
import { DatasetsView } from './views/DatasetsView';
import { OverviewView } from './views/OverviewView';
import { ReviewView } from './views/ReviewView';
import { TracesView } from './views/TracesView';

export default function App() {
  const [theme, setTheme] = useState<ThemeMode>('light');
  const [lang, setLang] = useState<LangMode>('zh');
  const [view, setView] = useState<ViewKey>('overview');
  const [dbDialect, setDbDialect] = useState('postgresql');
  const [authRequired, setAuthRequired] = useState(false);
  const [userRole, setUserRole] = useState<UserRole>('admin');
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [projects, setProjects] = useState<ProjectInfo[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string>('default');
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [datasets, setDatasets] = useState<DatasetInfo[]>([]);
  const [judges, setJudges] = useState<JudgeTemplateInfo[]>([]);
  const [allRuns, setAllRuns] = useState<EvalRunInfo[]>([]);
  const [activeAgentId, setActiveAgentId] = useState<string>('');
  const [activeRun, setActiveRun] = useState<EvalRunInfo | null>(null);
  const [activeDiff, setActiveDiff] = useState<RunDiffResponse | null>(null);
  const [activeDiag, setActiveDiag] = useState<DiagnoseResponse | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);

  // Modals & Drawers
  const [runModalOpen, setRunModalOpen] = useState(false);
  const [importModalTab, setImportModalTab] = useState<'upload' | 'system' | 'ai' | null>(null);
  const [inspectSuite, setInspectSuite] = useState<DatasetInfo | null>(null);
  const [inspectTrace, setInspectTrace] = useState<EvalResultRecord | null>(null);
  const [agentModalState, setAgentModalState] = useState<{ open: boolean; agent: AgentItem | null; error?: string | null }>({
    open: false,
    agent: null,
    error: null,
  });

  // Live run progress + leak-proof stream handles
  const [liveRun, setLiveRun] = useState<{ id: string; title: string; step: string; progress: number } | null>(null);
  const [cancellingRun, setCancellingRun] = useState(false);
  const esRef = useRef<EventSource | null>(null);
  const pollRef = useRef<number | null>(null);

  const stopLiveStream = useCallback(() => {
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => stopLiveStream();
  }, [stopLiveStream]);

  useEffect(() => {
    setOnAuthRequired(() => setAuthModalOpen(true));
    return () => setOnAuthRequired(null);
  }, []);

  // Toast
  const [toast, setToast] = useState<{ message: string | null; kind: ToastKind }>({ message: null, kind: 'info' });
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((message: string, kind: ToastKind = 'info') => {
    setToast({ message, kind });
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast({ message: null, kind: 'info' }), kind === 'error' ? 4200 : 3000);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  }, [lang]);

  const loadRunForAgent = useCallback(async (agent: AgentItem | null) => {
    setActiveDiag(null);
    if (!agent?.latest_run) {
      setActiveRun(null);
      setActiveDiff(null);
      return;
    }
    try {
      const detail = await evalApi.getRun(agent.latest_run.id);
      setActiveRun(detail);
      if (detail.baseline_run_id) {
        try {
          setActiveDiff(await evalApi.getRunDiff(detail.id));
        } catch {
          setActiveDiff(null);
        }
      } else {
        setActiveDiff(null);
      }
    } catch {
      setActiveRun(null);
      setActiveDiff(null);
    }
  }, []);

  const refreshAll = useCallback(
    async (preferAgentId?: string) => {
      try {
        const [h, meRes, projRes, ag, ds, runsRes, judgesRes] = await Promise.all([
          evalApi.health(),
          evalApi.authMe().catch(() => ({ auth_required: false, role: 'admin' as UserRole })),
          evalApi.listProjects().catch(() => ({ items: [] as ProjectInfo[] })),
          evalApi.listAgents(),
          evalApi.listDatasets(),
          evalApi.listRuns(undefined, 50),
          evalApi.listJudges(),
        ]);
        setDbDialect(h.database_dialect || 'postgresql');
        setAuthRequired(Boolean(meRes.auth_required));
        setUserRole(meRes.role || 'admin');
        setProjects(projRes.items);
        setAgents(ag.items);
        setDatasets(ds.items);
        setAllRuns(runsRes.items);
        setJudges(judgesRes.items);
        const targetId =
          preferAgentId && ag.items.some((a) => a.id === preferAgentId)
            ? preferAgentId
            : activeAgentId && ag.items.some((a) => a.id === activeAgentId)
              ? activeAgentId
              : ag.items[0]?.id || '';
        setActiveAgentId(targetId);
        const target = ag.items.find((a) => a.id === targetId) || null;
        await loadRunForAgent(target);
      } catch (e) {
        showToast((e as Error).message, 'error');
      }
    },
    [activeAgentId, loadRunForAgent, showToast],
  );

  useEffect(() => {
    void refreshAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const closeAllModals = useCallback(() => {
    setRunModalOpen(false);
    setImportModalTab(null);
    setInspectSuite(null);
    setInspectTrace(null);
    setAuthModalOpen(false);
    setAgentModalState({ open: false, agent: null, error: null });
    setMobileOpen(false);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeAllModals();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [closeAllModals]);

  const activeAgent = agents.find((a) => a.id === activeAgentId) || agents[0] || null;
  const failCount = activeRun ? (activeRun.results || []).filter((r) => !r.passed).length : 0;

  const handleSelectProject = async (id: string) => {
    setApiProjectId(id);
    setActiveProjectId(id);
    await refreshAll();
    const proj = projects.find((p) => p.id === id);
    showToast(lang === 'zh' ? `已切换项目空间：${proj?.name || id}` : `Switched workspace: ${proj?.name || id}`, 'info');
  };

  const handleCreateProject = async (name: string) => {
    try {
      const created = await evalApi.createProject({ name, description: '' });
      setApiProjectId(created.id);
      setActiveProjectId(created.id);
      await refreshAll();
      showToast(lang === 'zh' ? `已创建项目空间「${created.name}」` : `Created workspace "${created.name}"`, 'success');
    } catch (e) {
      showToast((e as Error).message, 'error');
    }
  };

  const handleSelectAgent = async (id: string) => {
    setActiveAgentId(id);
    const target = agents.find((a) => a.id === id) || null;
    await loadRunForAgent(target);
    if (target) showToast(lang === 'zh' ? `已切换至评测目标：${target.name}` : `Active target: ${target.name}`, 'info');
  };

  const handleCompareRuns = async (baselineId: string, currentId: string) => {
    try {
      const diffRes = await evalApi.getRunDiff(currentId, baselineId);
      setActiveDiff(diffRes);
    } catch (e) {
      showToast((e as Error).message, 'error');
    }
  };

  const handleExecuteRun = async (
    agentId: string,
    datasetIds: string[],
    repeatK: number,
    grader: 'rules' | 'hybrid',
    judgeTemplateIds: string[] = [],
    options?: { label?: string; systemPromptOverride?: string },
  ) => {
    setRunModalOpen(false);
    setActiveAgentId(agentId);
    stopLiveStream();
    setCancellingRun(false);
    try {
      const created = await evalApi.launchRun({
        agent_id: agentId,
        dataset_ids: datasetIds,
        repeat_k: repeatK,
        grader_mode: grader,
        judge_template_ids: judgeTemplateIds,
        label: options?.label,
        system_prompt_override: options?.systemPromptOverride,
      });
      setLiveRun({ id: created.id, title: `${created.label} (${created.id})`, step: created.current_step || '正在执行...', progress: 5 });

      const finishRun = (cur: { seq: number; status: string; summary: { pass_rate: number; hard_gates_all_pass: boolean } }) => {
        stopLiveStream();
        setCancellingRun(false);
        window.setTimeout(async () => {
          setLiveRun(null);
          await refreshAll(agentId);
          const sum = cur.summary;
          const allGood = cur.status === 'completed' && sum.hard_gates_all_pass && Number(sum.pass_rate || 0) >= 90;
          const zhMsg =
            cur.status === 'completed'
              ? `第 ${cur.seq} 次评测完成 · 综合通过率 ${sum.pass_rate}%（${sum.hard_gates_all_pass ? '硬门禁全部通过' : '存在硬门禁拦截'}）`
              : `第 ${cur.seq} 次评测已结束（状态：${cur.status}）`;
          const enMsg = `Run #${cur.seq} ${cur.status.toUpperCase()} · Pass Rate ${sum.pass_rate}%`;
          showToast(lang === 'zh' ? zhMsg : enMsg, allGood ? 'success' : 'error');
        }, 300);
      };

      const startLightweightPoll = () => {
        stopLiveStream();
        pollRef.current = window.setInterval(async () => {
          try {
            const cur = await evalApi.getRunStatus(created.id);
            setLiveRun({ id: cur.id, title: `${cur.label} (${cur.id})`, step: cur.current_step || cur.status, progress: cur.progress || 0 });
            if (['completed', 'failed', 'cancelled'].includes(cur.status)) {
              finishRun(cur);
            }
          } catch {
            stopLiveStream();
            setLiveRun(null);
          }
        }, 600);
      };

      if (typeof EventSource !== 'undefined') {
        let sseUrl = `/api/runs/${encodeURIComponent(created.id)}/events`;
        if (authRequired || getAuthToken()) {
          try {
            const ticketRes = await evalApi.createSseTicket();
            sseUrl += `?ticket=${encodeURIComponent(ticketRes.ticket)}`;
          } catch {
            // Fall back to polling if ticket creation fails
            startLightweightPoll();
            return;
          }
        }
        const es = new EventSource(sseUrl);
        esRef.current = es;
        let settled = false;
        es.onmessage = (ev) => {
          try {
            const cur = JSON.parse(ev.data);
            setLiveRun({ id: cur.id, title: `${cur.label} (${cur.id})`, step: cur.current_step || cur.status, progress: cur.progress || 0 });
            if (['completed', 'failed', 'cancelled'].includes(cur.status)) {
              settled = true;
              finishRun(cur);
            }
          } catch {
            // ignore malformed frame
          }
        };
        es.onerror = () => {
          if (esRef.current === es) {
            es.close();
            esRef.current = null;
          }
          if (!settled) startLightweightPoll();
        };
      } else {
        startLightweightPoll();
      }
    } catch (e) {
      showToast((e as Error).message, 'error');
    }
  };

  const handleCancelLiveRun = async () => {
    if (!liveRun || cancellingRun) return;
    setCancellingRun(true);
    try {
      await evalApi.cancelRun(liveRun.id);
      showToast(lang === 'zh' ? '已发送中止信号，等待当前用例退出...' : 'Cancellation requested...', 'info');
    } catch (e) {
      setCancellingRun(false);
      showToast((e as Error).message, 'error');
    }
  };

  const handleCloneDataset = async (ds: DatasetInfo) => {
    try {
      const cloned = await evalApi.cloneDataset(ds.id, {
        new_name: `${ds.name} (Copy)`,
        bind_agent_ids: activeAgent ? [activeAgent.id] : [],
      });
      await refreshAll(activeAgent?.id);
      setInspectSuite(cloned);
      showToast(lang === 'zh' ? `已克隆评测集「${cloned.name}」` : `Cloned "${cloned.name}"`, 'success');
    } catch (e) {
      showToast((e as Error).message, 'error');
    }
  };

  const handleDeleteDataset = async (ds: DatasetInfo) => {
    try {
      await evalApi.deleteDataset(ds.id);
      if (inspectSuite?.id === ds.id) setInspectSuite(null);
      await refreshAll(activeAgent?.id);
      showToast(lang === 'zh' ? `已删除自定义评测集「${ds.name}」` : `Deleted "${ds.name}"`, 'info');
    } catch (e) {
      showToast((e as Error).message, 'error');
    }
  };

  const handleTestAgent = async (a: AgentItem) => {
    try {
      const r = await evalApi.testAgent(a.id);
      if (r.ok) {
        const code = r.status_code ? `HTTP ${r.status_code}` : '200';
        const ms = r.latency_ms ? ` · 延迟 ${r.latency_ms}ms` : '';
        const authNote = r.auth_configured ? ' · 鉴权有效' : '';
        showToast(lang === 'zh' ? `连通性检测通过（${code}${ms}${authNote}）` : `Connected (${code})`, 'success');
      } else {
        const reason = r.error || `HTTP ${r.status_code || '不可达'}`;
        showToast(lang === 'zh' ? `连通性/鉴权未通过：${reason}，已为你打开配置弹窗` : `Failed: ${reason}`, 'error');
        setAgentModalState({ open: true, agent: a, error: reason });
      }
    } catch (e) {
      const reason = (e as Error).message;
      showToast(lang === 'zh' ? `检测异常：${reason}` : reason, 'error');
      setAgentModalState({ open: true, agent: a, error: reason });
    }
  };

  const handleBindDataset = async (datasetId: string) => {
    if (!activeAgent) return;
    try {
      await evalApi.bindDataset(datasetId, activeAgent.id, true);
      await refreshAll(activeAgent.id);
      showToast(lang === 'zh' ? '已更新 PostgreSQL 评测集绑定' : 'Dataset binding saved', 'success');
    } catch (e) {
      showToast((e as Error).message, 'error');
    }
  };

  const handleDiagnose = async () => {
    if (!activeRun) return;
    try {
      const d = await evalApi.diagnoseRun(activeRun.id);
      setActiveDiag(d);
      showToast(lang === 'zh' ? 'Eval Agent 归因诊断完成' : 'Diagnosis complete', 'success');
    } catch (e) {
      showToast((e as Error).message, 'error');
    }
  };

  const anyOverlayOpen = Boolean(runModalOpen || importModalTab || inspectSuite || inspectTrace || authModalOpen || agentModalState.open || mobileOpen);

  return (
    <div className="shell">
      <Sidebar
        lang={lang}
        view={view}
        projects={projects}
        activeProjectId={activeProjectId}
        agents={agents}
        activeAgent={activeAgent}
        datasetCount={datasets.length}
        failCount={failCount}
        dbDialect={dbDialect}
        mobileOpen={mobileOpen}
        onSelectProject={(id) => void handleSelectProject(id)}
        onCreateProject={handleCreateProject}
        onSelectAgent={(id) => void handleSelectAgent(id)}
        onSelectView={(v) => {
          setView(v);
          setMobileOpen(false);
        }}
        onConnectNew={() => {
          setView('targets');
          setAgentModalState({ open: true, agent: null, error: null });
        }}
      />

      <div className="workspace">
        <Topbar
          lang={lang}
          theme={theme}
          view={view}
          activeAgent={activeAgent}
          activeRun={activeRun}
          authRequired={authRequired}
          userRole={userRole}
          onOpenAuth={() => setAuthModalOpen(true)}
          onToggleMobile={() => setMobileOpen((v) => !v)}
          onSetTheme={setTheme}
          onSetLang={setLang}
          onOpenImport={() => setImportModalTab('upload')}
          onOpenRun={() => setRunModalOpen(true)}
        />

        {liveRun && (
          <div style={{ padding: '10px 26px', background: 'var(--bg-card)', borderBottom: '1px solid var(--border-soft)' }}>
            <div style={{ maxWidth: 1280, margin: '0 auto', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12.5 }}>
                <span className="live-dot" style={{ color: 'var(--slate-indigo)' }} />
                <strong>{liveRun.title}</strong>
                <span style={{ color: 'var(--ink-muted)' }}>{liveRun.step}</span>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, width: 340, maxWidth: '100%' }}>
                <div style={{ flex: 1, height: 5, background: 'var(--bg-subtle)', borderRadius: 999, overflow: 'hidden' }}>
                  <div style={{ height: '100%', width: `${liveRun.progress}%`, background: 'var(--slate-indigo)', borderRadius: 999, transition: 'width 220ms ease' }} />
                </div>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-secondary)', width: 38, textAlign: 'right' }}>
                  {Math.round(liveRun.progress)}%
                </span>
                <button
                  type="button"
                  className="btn-ghost"
                  style={{ fontSize: 11.5, padding: '3px 9px', color: 'var(--rose)', borderColor: 'var(--rose-soft)' }}
                  disabled={cancellingRun}
                  onClick={() => void handleCancelLiveRun()}
                >
                  {cancellingRun ? (lang === 'zh' ? '中止中...' : 'Stopping...') : lang === 'zh' ? '中止评测' : 'Cancel'}
                </button>
              </div>
            </div>
          </div>
        )}

        <main className="main-content">
          {view === 'overview' && (
            <OverviewView
              lang={lang}
              agent={activeAgent}
              run={activeRun}
              diff={activeDiff}
              onOpenRunModal={() => setRunModalOpen(true)}
              onGoDatasets={() => setView('datasets')}
              onInspectTrace={(r) => setInspectTrace(r)}
            />
          )}
          {view === 'datasets' && (
            <DatasetsView
              lang={lang}
              activeAgent={activeAgent}
              datasets={datasets}
              onOpenImport={(tab) => setImportModalTab(tab)}
              onInspectSuite={(ds) => setInspectSuite(ds)}
              onBindSuite={(id) => void handleBindDataset(id)}
              onRunSuite={(dsId) => activeAgent && void handleExecuteRun(activeAgent.id, [dsId], 1, 'rules')}
              onCloneSuite={(ds) => void handleCloneDataset(ds)}
              onDeleteSuite={(ds) => void handleDeleteDataset(ds)}
            />
          )}
          {view === 'compare' && (
            <CompareView
              lang={lang}
              diff={activeDiff}
              runs={allRuns}
              agents={agents}
              onCompareRuns={(baseId, curId) => void handleCompareRuns(baseId, curId)}
              onToast={showToast}
            />
          )}
          {view === 'traces' && (
            <TracesView
              lang={lang}
              run={activeRun}
              diagnosis={activeDiag}
              judges={judges}
              onRunDiagnose={() => void handleDiagnose()}
              onSaveSuggestedPrompt={async (promptName, systemPrompt) => {
                try {
                  const saved = await evalApi.createPrompt({
                    name: promptName,
                    label: 'draft',
                    system_prompt: systemPrompt,
                    description: 'Generated by Eval Agent root-cause diagnosis',
                  });
                  showToast(
                    lang === 'zh'
                      ? `已将优化 Prompt 存入「${saved.name} v${saved.version}」，请到「评审与标注 → Prompt 调试台」试跑`
                      : `Saved ${saved.name} v${saved.version}`,
                    'success',
                  );
                  setView('review');
                } catch (e) {
                  showToast((e as Error).message, 'error');
                }
              }}
              onInspectTrace={(r) => setInspectTrace(r)}
              onToast={showToast}
            />
          )}
          {view === 'review' && (
            <ReviewView
              lang={lang}
              agents={agents}
              activeRun={activeRun}
              judges={judges}
              datasets={datasets}
              onRefreshJudges={async () => {
                const res = await evalApi.listJudges();
                setJudges(res.items);
              }}
              onRefreshDatasets={async () => {
                const res = await evalApi.listDatasets();
                setDatasets(res.items);
              }}
              onLaunchWithPrompt={(agentId, datasetId, promptName, systemPrompt) => {
                setView('overview');
                void handleExecuteRun(agentId, [datasetId], 1, 'rules', [], {
                  label: `Prompt: ${promptName}`,
                  systemPromptOverride: systemPrompt,
                });
              }}
              onToast={showToast}
            />
          )}
          {view === 'targets' && (
            <AgentsView
              lang={lang}
              agents={agents}
              datasets={datasets}
              onOpenNew={() => setAgentModalState({ open: true, agent: null, error: null })}
              onEditAgent={(a) => setAgentModalState({ open: true, agent: a, error: null })}
              onTestConn={(a) => void handleTestAgent(a)}
              onEvaluateAgent={(id) => {
                void handleSelectAgent(id);
                setView('overview');
              }}
              onRefreshAll={() => refreshAll(activeAgent?.id)}
              onToast={showToast}
            />
          )}
        </main>
      </div>

      {anyOverlayOpen && <div className="overlay" onClick={closeAllModals} />}

      {inspectTrace && <TraceSheet lang={lang} result={inspectTrace} onClose={() => setInspectTrace(null)} />}

      {agentModalState.open && (
        <AgentModal
          lang={lang}
          agent={agentModalState.agent}
          initialError={agentModalState.error}
          datasets={datasets}
          onClose={() => setAgentModalState({ open: false, agent: null, error: null })}
          onSaved={async (savedId) => {
            await refreshAll(savedId);
          }}
          onDeleted={async () => {
            await refreshAll();
          }}
          onToast={showToast}
        />
      )}

      {runModalOpen && (
        <RunModal
          lang={lang}
          agents={agents}
          datasets={datasets}
          judges={judges}
          initialAgentId={activeAgent?.id || ''}
          onClose={() => setRunModalOpen(false)}
          onLaunch={(aid, dsIds, k, g, jIds) => void handleExecuteRun(aid, dsIds, k, g, jIds)}
        />
      )}

      {importModalTab && (
        <ImportModal
          lang={lang}
          initialTab={importModalTab}
          agents={agents}
          activeAgent={activeAgent}
          datasets={datasets}
          onClose={() => setImportModalTab(null)}
          onDone={async (goDatasets) => {
            await refreshAll(activeAgent?.id);
            if (goDatasets) setView('datasets');
          }}
          onToast={showToast}
        />
      )}

      {inspectSuite && (
        <SuiteModal
          lang={lang}
          dataset={inspectSuite}
          activeAgent={activeAgent}
          onClose={() => setInspectSuite(null)}
          onBind={(id) => void handleBindDataset(id)}
          onRun={(dsId) => activeAgent && void handleExecuteRun(activeAgent.id, [dsId], 1, 'rules')}
          onClone={(ds) => void handleCloneDataset(ds)}
          onDeleteDataset={(ds) => void handleDeleteDataset(ds)}
          onUpdated={(updatedDs) => {
            setInspectSuite(updatedDs);
            setDatasets((prev) => prev.map((d) => (d.id === updatedDs.id ? updatedDs : d)));
          }}
          onToast={showToast}
        />
      )}

      {authModalOpen && (
        <AuthGateModal
          lang={lang}
          onAuthenticated={(role) => {
            setUserRole(role);
            void refreshAll(activeAgent?.id);
            showToast(lang === 'zh' ? `已切换为 ${role.toUpperCase()} 权限` : `Authenticated as ${role}`, 'success');
          }}
          onClose={() => setAuthModalOpen(false)}
        />
      )}

      <Toast message={toast.message} kind={toast.kind} />
    </div>
  );
}
