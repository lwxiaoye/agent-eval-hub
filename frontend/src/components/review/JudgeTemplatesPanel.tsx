import { useState } from 'react';
import { evalApi } from '../../api';
import type { JudgeScoreType, JudgeTemplateInfo, LangMode, ToastKind } from '../../types';

interface JudgeTemplatesPanelProps {
  lang: LangMode;
  judges: JudgeTemplateInfo[];
  onRefreshJudges: () => Promise<void>;
  onToast: (msg: string, kind?: ToastKind) => void;
}

function getJudgeThemeClass(tpl: JudgeTemplateInfo): string {
  const id = tpl.id.toLowerCase();
  if (id.includes('safety') || id.includes('compliance')) return 'judge-card-rose';
  if (tpl.score_type === 'numeric_1_5') return 'judge-card-iris';
  if (id.includes('faithful') || id.includes('rag')) return 'judge-card-jade';
  return 'judge-card-indigo';
}

export function JudgeTemplatesPanel({ lang, judges, onRefreshJudges, onToast }: JudgeTemplatesPanelProps) {
  const [showJudgeForm, setShowJudgeForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [expandedPromptId, setExpandedPromptId] = useState<string | null>(null);
  const [jName, setJName] = useState('');
  const [jDesc, setJDesc] = useState('');
  const [jType, setJType] = useState<JudgeScoreType>('binary');
  const [jThreshold, setJThreshold] = useState('1.0');
  const [jModel, setJModel] = useState('');
  const [jPrompt, setJPrompt] = useState(
    'You are a strict AI evaluator.\n\nUser Prompt:\n{{prompt}}\n\nExpected Criteria:\n{{expected}}\n\nAgent Answer:\n{{answer}}\n\nReturn ONLY JSON: {"passed": true|false, "reason": "short justification"}',
  );

  const openEdit = (tpl: JudgeTemplateInfo) => {
    setEditingId(tpl.id);
    setJName(tpl.name);
    setJDesc(tpl.description || '');
    setJType(tpl.score_type);
    setJThreshold(String(tpl.pass_threshold));
    setJModel(tpl.model || '');
    setJPrompt(tpl.system_prompt);
    setShowJudgeForm(true);
  };

  const handleSaveJudge = async () => {
    if (!jName.trim() || !jPrompt.trim()) {
      onToast(lang === 'zh' ? '请填写裁判名称和评分规则' : 'Name and prompt are required', 'error');
      return;
    }
    try {
      if (editingId) {
        await evalApi.updateJudge(editingId, {
          name: jName.trim(),
          description: jDesc.trim(),
          score_type: jType,
          pass_threshold: Number(jThreshold) || (jType === 'numeric_1_5' ? 4.0 : 1.0),
          system_prompt: jPrompt.trim(),
          model: jModel.trim(),
        });
      } else {
        await evalApi.createJudge({
          name: jName.trim(),
          description: jDesc.trim(),
          score_type: jType,
          pass_threshold: Number(jThreshold) || (jType === 'numeric_1_5' ? 4.0 : 1.0),
          system_prompt: jPrompt.trim(),
          model: jModel.trim(),
        });
      }
      setEditingId(null);
      setJName('');
      setJDesc('');
      setJModel('');
      setShowJudgeForm(false);
      await onRefreshJudges();
      onToast(
        editingId
          ? lang === 'zh'
            ? 'AI 裁判模板已更新'
            : 'Judge template updated'
          : lang === 'zh'
            ? '自定义 AI 裁判已创建'
            : 'Judge template created',
        'success',
      );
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

  return (
    <>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16, flexWrap: 'wrap', gap: 10 }}>
        <div style={{ fontSize: 13, color: 'var(--ink-secondary)' }}>
          {lang === 'zh'
            ? 'AI 裁判可以帮你自动批改复杂回答。点击「发起评测 → 规则 + Judge」即可勾选启用。'
            : 'AI Judges automatically score complex answers. Select them in Run Modal under Rules + Judge.'}
        </div>
        <button
          type="button"
          className="btn-primary"
          onClick={() => {
            setEditingId(null);
            setShowJudgeForm((v) => !v);
          }}
        >
          {showJudgeForm ? (lang === 'zh' ? '收起表单' : 'Close Form') : lang === 'zh' ? '+ 新建 AI 裁判' : '+ New AI Judge'}
        </button>
      </div>

      {showJudgeForm && (
        <div className="card anim-in" style={{ padding: '20px 24px', marginBottom: 18 }}>
          <h3 style={{ margin: '0 0 14px', fontSize: 15, fontWeight: 650 }}>
            {editingId
              ? lang === 'zh'
                ? '编辑自定义 AI 裁判'
                : 'Edit Custom AI Judge'
              : lang === 'zh'
                ? '新建自定义 AI 裁判'
                : 'Create Custom AI Judge'}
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
            <button
              type="button"
              className="btn-ghost"
              onClick={() => {
                setEditingId(null);
                setShowJudgeForm(false);
              }}
            >
              {lang === 'zh' ? '取消' : 'Cancel'}
            </button>
            <button type="button" className="btn-primary" onClick={() => void handleSaveJudge()}>
              {editingId ? (lang === 'zh' ? '保存修改' : 'Save Changes') : lang === 'zh' ? '保存裁判模板' : 'Save Judge'}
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
                  {(tpl.calibration_examples?.length ?? 0) > 0 && (
                    <span className="chip chip-jade mono" style={{ fontSize: 10.5 }}>
                      {lang === 'zh' ? `已校准 ${tpl.calibration_examples!.length} 例` : `${tpl.calibration_examples!.length} Few-Shot`}
                    </span>
                  )}
                </div>
                {!tpl.is_builtin && (
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button
                      type="button"
                      className="btn-ghost"
                      style={{ padding: '3px 9px', fontSize: 11.5 }}
                      onClick={() => openEdit(tpl)}
                    >
                      {lang === 'zh' ? '编辑' : 'Edit'}
                    </button>
                    <button
                      type="button"
                      className="btn-ghost"
                      style={{ padding: '3px 9px', fontSize: 11.5, color: 'var(--rose)' }}
                      onClick={() => void handleDeleteJudge(tpl)}
                    >
                      {lang === 'zh' ? '删除' : 'Delete'}
                    </button>
                  </div>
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
  );
}
