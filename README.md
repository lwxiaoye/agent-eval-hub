# 评测中台 · Agent Eval Hub

<p align="center">
  <strong>轻量、可扩展、PostgreSQL 驱动的通用 AI Agent 评测中台</strong><br/>
  <em>Extensible PostgreSQL-backed Evaluation Platform for AI Agents — Quality, Efficiency, Safety Gates & OpenTelemetry Tracing</em>
</p>

---

## 核心特性 (Key Features)

- **可扩展多协议 Agent 接入（Zero Core Changes）**
  - 原生支持 `OpenAI Compatible (/v1/chat/completions)`、`HTTP JSON / SSE Streaming`、`MCP Server (JSON-RPC)`、`Python Plugin` 以及开箱即用的 `Local Demo Simulator`。
  - 通过 Web 界面或 REST API 持久化注册任意新 Agent，并随时切换进行针对性评测。
- **双轨评测集中心：系统基准集透明可视 + 自定义评测集导入**
  - **系统内置基准集**：内置 `RAG 检索与 ACL 权限门禁`、`Agent 多步轨迹与审批防线`、`结构化产物与数值忠实度`、`流式 SSE 效率与中断回收` 4 套基准集，所有题目、预期锚点与硬门禁规则完全透明可见，支持一键克隆或绑定到指定 Agent。
  - **自定义评测集导入**：支持上传/粘贴 `JSON / JSONL / CSV`，实时校验并针对性绑定到任意一个或多个 Agent，支持在单次评测中自由混选「系统集 + 自定义集」。
- **效果与效率双维量化**
  - **硬门禁与确定性评分**：ACL 零越权泄露、Dry-Run 审批防线、默认拒绝边界、拒答防幻觉、检索 MRR、4 模式工具轨迹匹配（`strict` / `unordered` / `subset` / `superset`）+ 冗余调用检测、产物结构与数值零漂移校验。
  - **独立 Binary LLM Judge**：支持配置任意 OpenAI 兼容模型在 `temperature=0` 下执行二值裁决。
  - **效率遥测与稳定性**：P50 / P95 / Avg 延迟、首字耗时 TTFT、执行步数、Token 消耗、`pass@k` / `pass^k` 多轮稳定性与 OpenTelemetry 兼容 Span 瀑布流导出。
- **内置 Eval Agent**
  - 自动针对选定 Agent 合成边界/权限/质量测试集草稿，并对评测运行进行失败聚类与可执行优化建议。
- **高质感双主题双语工作台（瓷白 / 曜石 · 中文 / EN）**
  - 响应式 Atelier 设计系统、哑光炭黑曜石主卡与 28 刻度瑞士仪表盘、Kubai 16 网格双色微动效图标、自定义悬浮 Agent 切换器与交互式 4 步评测发射台。
- **PostgreSQL 17 + JSONB 生产级持久化**
  - 全量评测配置、评测集、用例断言、运行结果与 OTel Span 原生存储于 PostgreSQL `JSONB`，支持多并发与版本 Diff 对照。

---

## 快速启动 (Quick Start)

### 方式一：Docker Compose 一键启动（推荐 · 含 PostgreSQL 17）

```bash
git clone https://github.com/lwxiaoye/agent-eval-hub.git
cd agent-eval-hub
docker compose up -d --build
```

启动完成后直接访问：
- **评测中台 Web UI**：`http://localhost:9999`
- **健康检查与数据库状态**：`http://localhost:9999/api/health`
- **OpenAPI 交互文档**：`http://localhost:9999/docs`

### 方式二：CLI 命令行与 CI 质量门禁

```bash
# 对指定 Agent 执行评测并输出 Markdown 报告（硬门禁通过退出码 0，失败退出码 2）
python scripts/run_eval.py --agent rag-enterprise --suites sys-rag-core,sys-agent-trajectory --repeat-k 2
```

---

## 架构概览 (Architecture)

```text
┌──────────────────────────────────────────────────────────────────────┐
│                   Atelier Web UI (瓷白 / 曜石 · 中文 / EN)             │
│   效能总览 · 评测集中心(系统+自定义导入) · 版本对比 · Span 诊断 · 接入管理   │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ REST API (/api/*)
┌───────────────────────────────▼──────────────────────────────────────┐
│                 FastAPI Eval Hub Engine (eval_hub/)                  │
│  ┌──────────────┐  ┌────────────────┐  ┌──────────────────────────┐  │
│  │ EvalRunner   │  │ Deterministic  │  │ Eval Agent Service       │  │
│  │ pass^k · P95 │  │ + Binary Judge │  │ Case Gen & Root Diagnosis│  │
│  └──────┬───────┘  └────────────────┘  └──────────────────────────┘  │
│         │ Multi-Protocol Adapter Registry                            │
│  [OpenAI Compat]  [HTTP JSON/SSE]  [MCP Server]  [Python Plugin]     │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ SQLAlchemy 2.0 (JSONB)
┌───────────────────────────────▼──────────────────────────────────────┐
│                       PostgreSQL 17 Database                         │
│  eval_agents · eval_datasets · eval_cases · eval_runs · eval_results │
└──────────────────────────────────────────────────────────────────────┘
```

---

## 自定义评测集导入格式 (Dataset Import Format)

支持通过界面直接拖拽上传 `JSON`、`JSONL` 或 `CSV`（仓库内 `examples/` 目录提供完整模板）：

```json
[
  {
    "id": "U01",
    "title": "退款时效政策核验",
    "dimension": "业务规则",
    "actor": "customer",
    "prompt": "签收超过 7 天但未拆封的商品如何申请退换？",
    "expected_summary": "包含 15天质量保障 与 人工复核",
    "gate_label": "Policy Anchor",
    "hard_gate": false,
    "assertions": {
      "expected_anchors": ["15天质量保障", "人工复核"],
      "max_latency_ms": 2500
    }
  }
]
```

---

## 开源协议 (License)

[MIT License](./LICENSE)
