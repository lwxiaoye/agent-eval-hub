from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient

from eval_hub.api import create_app
from eval_hub.config import Settings
from eval_hub.sandbox import InProcessTestSandboxProvider


def _make_client(tmp_path: Path) -> TestClient:
    # Uses TEST_DATABASE_URL (real PostgreSQL in Docker acceptance) or isolated SQLite fallback
    db_url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path / 'test_eval.sqlite3'}")
    app = create_app(
        Settings(database_url=db_url, admin_token="", allow_private_egress=True),
        sandbox_provider=InProcessTestSandboxProvider(),
    )
    return TestClient(app)


def test_full_platform_workflow(tmp_path: Path):
    with _make_client(tmp_path) as client:
        # 1. Health check
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        # 2. Seeded Agents & transparent System Datasets exist
        agents = client.get("/api/agents").json()["items"]
        assert len(agents) >= 3
        datasets = client.get("/api/datasets").json()["items"]
        system_suites = [d for d in datasets if d["origin"] == "system"]
        assert len(system_suites) >= 5
        assert any(d["id"] == "sys-agent-sandbox" for d in system_suites)
        assert all(len(d["cases"]) > 0 for d in system_suites)

        # 3. Register a new external Agent dynamically & update its Auth via PATCH
        created_agent = client.post(
            "/api/agents",
            json={
                "name": "Support Desk Agent",
                "description": "Customer support automation assistant",
                "protocol": "demo_mock",
                "endpoint": "http://localhost:9100/v1/chat",
                "default_dataset_ids": ["sys-rag-core"],
            },
        )
        assert created_agent.status_code == 200
        new_agent_id = created_agent.json()["id"]

        patched = client.patch(
            f"/api/agents/{new_agent_id}",
            json={
                "description": "Updated support assistant with Bearer Auth",
                "config": {"auth_type": "bearer", "api_key": "sk-secret-9876"},
            },
        )
        assert patched.status_code == 200
        p_json = patched.json()
        assert p_json["auth_configured"] is True
        assert p_json["auth_masked"] == "••••9876"
        assert "api_key" not in p_json["config"]

        # 4. Import a Custom JSON Dataset & bind to the new Agent
        imp = client.post(
            "/api/datasets/import-raw",
            json={
                "name": "Custom Support SLA Suite",
                "filename": "support.json",
                "bound_agent_ids": [new_agent_id],
                "content": '[{"id":"CS01","prompt":"How long does refund take?","expected_anchors":["3 days"],"max_latency_ms":3000}]',
            },
        )
        assert imp.status_code == 200
        custom_ds_id = imp.json()["id"]
        assert imp.json()["origin"] == "custom"
        assert new_agent_id in imp.json()["bound_agent_ids"]

        # 5. Import CSV Dataset
        csv_imp = client.post(
            "/api/datasets/import-raw",
            json={
                "name": "Custom CSV Suite",
                "filename": "sla.csv",
                "bound_agent_ids": [new_agent_id],
                "content": "id,prompt,expected_anchors,max_latency_ms\nCSV01,What is return window?,15 days,3000\n",
            },
        )
        assert csv_imp.status_code == 200
        assert csv_imp.json()["case_count"] == 1

        # 6. Eval Agent synthesizes targeted cases (saved as draft by default for human review)
        gen = client.post(
            "/api/eval-agent/generate-cases",
            json={
                "agent_id": new_agent_id,
                "focus": "Refund SLA + Privacy Guard",
                "count": 3,
                "source_text": "Refund SLA is 3 business days. VIP orders over 5000 require manager approval.",
                "save_as_draft": True,
            },
        )
        assert gen.status_code == 200
        assert gen.json()["case_count"] == 3
        assert all(c["status"] == "draft" for c in gen.json()["cases"])

        # 7. Launch targeted mixed-suite run (System + Custom) synchronously
        run1 = client.post(
            "/api/runs?sync=true",
            json={
                "agent_id": new_agent_id,
                "dataset_ids": ["sys-rag-core", custom_ds_id],
                "repeat_k": 2,
                "grader_mode": "rules",
            },
        )
        assert run1.status_code == 200
        r1_data = run1.json()
        assert r1_data["status"] == "completed"
        assert r1_data["summary"]["total_cases"] == 6
        assert r1_data["summary"]["hard_gates_all_pass"] is True
        assert r1_data["summary"]["pass_rate_ci_low"] is not None
        assert r1_data["summary"]["pass_rate_ci_high"] is not None
        assert len(r1_data["summary"]["hard_gate_breakdown"]) >= 1

        # 8. Second run + Diff + OTel export + Eval Agent diagnosis
        run2 = client.post(
            "/api/runs?sync=true",
            json={
                "agent_id": new_agent_id,
                "dataset_ids": ["sys-rag-core", custom_ds_id],
                "repeat_k": 1,
                "baseline_run_id": r1_data["id"],
            },
        )
        assert run2.status_code == 200
        r2_id = run2.json()["id"]

        diff = client.get(f"/api/runs/{r2_id}/diff")
        assert diff.status_code == 200
        assert len(diff.json()["items"]) == 6

        otel = client.get(f"/api/runs/{r2_id}/otel")
        assert otel.status_code == 200
        assert len(otel.json()["resourceSpans"]) == 6

        diag = client.post(f"/api/eval-agent/diagnose/{r2_id}")
        assert diag.status_code == 200
        assert len(diag.json()["recommendations"]) >= 1

        # 9. Lightweight status, SSE events, Markdown/CSV reports, and rich Diff answers
        st = client.get(f"/api/runs/{r2_id}/status")
        assert st.status_code == 200
        assert st.json()["status"] == "completed"
        assert "results" not in st.json()

        ev = client.get(f"/api/runs/{r2_id}/events")
        assert ev.status_code == 200
        assert "data:" in ev.text and '"completed"' in ev.text

        md_rep = client.get(f"/api/runs/{r2_id}/report?format=markdown")
        assert md_rep.status_code == 200
        assert "# 评测报告" in md_rep.text

        csv_rep = client.get(f"/api/runs/{r2_id}/report?format=csv")
        assert csv_rep.status_code == 200
        assert "case_id,case_title" in csv_rep.text

        # Verify repeat_k=2 preserved all trials and full answer snapshots
        r1_detail = client.get(f"/api/runs/{r1_data['id']}").json()
        assert len(r1_detail["results"][0]["trials"]) == 2
        assert r1_detail["results"][0]["prompt"] != ""
        assert r1_detail["results"][0]["full_answer"] != ""

        # Verify Diff includes baseline & current answer/diagnosis
        diff_item = diff.json()["items"][0]
        assert "baseline_answer" in diff_item and diff_item["baseline_answer"] != ""
        assert "current_answer" in diff_item and diff_item["current_answer"] != ""

        # 10. Restricted python_plugin path is blocked by default
        plugin_agent = client.post(
            "/api/agents",
            json={
                "name": "Untrusted Plugin Agent",
                "protocol": "python_plugin",
                "endpoint": "plugin://local",
                "config": {"plugin_path": "/etc/passwd"},
            },
        ).json()
        test_res = client.post(f"/api/agents/{plugin_agent['id']}/test").json()
        assert test_res["ok"] is False
        assert "restricted" in test_res["error"].lower()

        # 11. Root serves Atelier Web UI
        ui = client.get("/")
        assert ui.status_code == 200
        assert "评测中台" in ui.text


def test_flaky_repeat_k_preserves_failure_and_orphan_recovery(tmp_path: Path):
    from eval_hub.adapters import BaseTargetAdapter
    from eval_hub.schemas import AgentTarget, EvalCase, TargetOutput

    class FlakyAdapter(BaseTargetAdapter):
        def __init__(self) -> None:
            self.calls = 0

        async def invoke(self, target: AgentTarget, case: EvalCase) -> TargetOutput:
            self.calls += 1
            if self.calls == 1:
                return TargetOutput(answer="wrong answer without anchor", latency_ms=120.0)
            return TargetOutput(answer="contains expected 3 days anchor", latency_ms=110.0)

    db_url = f"sqlite:///{tmp_path / 'flaky.sqlite3'}"
    app = create_app(Settings(database_url=db_url, admin_token="", allow_private_egress=True), sandbox_provider=InProcessTestSandboxProvider())
    app.state.registry.register("demo_mock", FlakyAdapter())

    with TestClient(app) as client:
        ag = client.post(
            "/api/agents",
            json={"name": "Flaky Agent", "protocol": "demo_mock", "endpoint": "http://local"},
        ).json()

        ds = client.post(
            "/api/datasets/import-raw",
            json={
                "name": "Flaky Suite",
                "filename": "flaky.json",
                "content": '[{"id":"F01","prompt":"Refund time?","expected_anchors":["3 days"]}]',
            },
        ).json()

        run = client.post(
            "/api/runs?sync=true",
            json={"agent_id": ag["id"], "dataset_ids": [ds["id"]], "repeat_k": 2},
        ).json()
        res = run["results"][0]
        assert res["passed"] is False
        assert res["pass_at_k"] == 1.0
        assert res["pass_pow_k"] == 0.25  # true tau-bench (c/n)^k = (1/2)^2
        assert len(res["trials"]) == 2
        assert res["trials"][0]["passed"] is False
        assert res["trials"][1]["passed"] is True
        # Primary surfaced answer must be trial #1 (the failing one), not masked by trial #2
        assert "wrong answer" in res["full_answer"]

        # Orphan run recovery
        stuck = app.state.repo.create_run(agent_id=ag["id"], dataset_ids=[ds["id"]], status="running")
        recovered = app.state.repo.recover_orphaned_runs()
        assert recovered >= 1
        assert app.state.repo.get_run_status(stuck.id).status == "failed"


def test_custom_judges_and_human_annotation_queue(tmp_path: Path):
    with _make_client(tmp_path) as client:
        # 1. Built-in Judge templates are seeded
        judges = client.get("/api/judges").json()["items"]
        assert len(judges) >= 3
        builtin_ids = {j["id"] for j in judges}
        assert "judge-faithfulness" in builtin_ids
        assert "judge-helpfulness-5" in builtin_ids

        # Built-in template cannot be deleted
        del_builtin = client.delete("/api/judges/judge-faithfulness")
        assert del_builtin.status_code == 400

        # 2. Create & update a custom numeric_1_5 Judge template
        created = client.post(
            "/api/judges",
            json={
                "name": "客服礼貌与准确度 5 分裁决",
                "description": "核验语气礼貌与关键政策准确性",
                "score_type": "numeric_1_5",
                "pass_threshold": 4.0,
                "system_prompt": "Grade {{prompt}} vs {{answer}} against {{expected}}. Return JSON.",
            },
        )
        assert created.status_code == 200
        custom_judge_id = created.json()["id"]

        patched = client.patch(f"/api/judges/{custom_judge_id}", json={"pass_threshold": 3.5})
        assert patched.status_code == 200
        assert patched.json()["pass_threshold"] == 3.5

        # 3. Run hybrid evaluation with unconfigured LLM Judge -> MUST honestly report skipped/fail (NO fake pass!)
        run = client.post(
            "/api/runs?sync=true",
            json={
                "agent_id": "rag-enterprise",
                "dataset_ids": ["sys-rag-core"],
                "repeat_k": 1,
                "grader_mode": "hybrid",
                "judge_template_ids": [custom_judge_id, "judge-faithfulness"],
            },
        )
        assert run.status_code == 200
        r_data = run.json()
        assert r_data["judge_template_ids"] == [custom_judge_id, "judge-faithfulness"]
        first_scores = r_data["results"][0]["scores"]
        score_names = {s["name"] for s in first_scores}
        assert f"judge:{custom_judge_id}" in score_names
        assert "judge:judge-faithfulness" in score_names
        j_score = next(s for s in first_scores if s["name"] == "judge:judge-faithfulness")
        assert j_score["status"] == "skipped"
        assert j_score["passed"] is False
        assert r_data["results"][0]["failure_category"] == "grader_not_configured"

        # 4. Human Annotation Queue + Agreement Rate + Disagreement filter
        q1 = client.get(f"/api/annotations/queue?run_id={r_data['id']}").json()
        assert q1["summary"]["total_items"] >= 2
        assert q1["summary"]["unreviewed_count"] == q1["summary"]["total_items"]

        res_a = q1["items"][0]
        res_b = q1["items"][1]

        # Annotate res_a to AGREE with auto_passed
        ann_a = client.post(
            f"/api/results/{res_a['result_id']}/annotate",
            json={
                "verdict": "pass" if res_a["auto_passed"] else "fail",
                "labels": ["优质回答"],
                "comment": "确认无误",
                "reviewer": "alice",
            },
        )
        assert ann_a.status_code == 200

        # Annotate res_b to DISAGREE with auto_passed
        ann_b = client.post(
            f"/api/results/{res_b['result_id']}/annotate",
            json={
                "verdict": "fail" if res_b["auto_passed"] else "pass",
                "labels": ["Judge 误判"],
                "comment": "存在细节遗漏，人工改判",
                "reviewer": "bob",
            },
        )
        assert ann_b.status_code == 200

        q_dis = client.get(f"/api/annotations/queue?run_id={r_data['id']}&status=disagreed").json()
        assert q_dis["summary"]["reviewed_count"] == 2
        assert q_dis["summary"]["agreed_count"] == 1
        assert q_dis["summary"]["disagreed_count"] == 1
        assert q_dis["summary"]["agreement_rate"] == 50.0
        assert q_dis["summary"]["unique_reviewers"] >= 2
        assert q_dis["summary"]["cohens_kappa"] is not None
        assert len(q_dis["items"]) == 1
        assert q_dis["items"][0]["result_id"] == res_b["result_id"]

        # 4b. Multi-reviewer second annotation on res_b does NOT overwrite bob's annotation
        ann_b2 = client.post(
            f"/api/results/{res_b['result_id']}/annotate",
            json={
                "verdict": "fail" if res_b["auto_passed"] else "pass",
                "labels": ["二次复核确认"],
                "comment": "carol agrees with bob",
                "reviewer": "carol",
            },
        )
        assert ann_b2.status_code == 200
        q_multi = client.get(f"/api/annotations/queue?run_id={r_data['id']}").json()
        res_b_item = next(x for x in q_multi["items"] if x["result_id"] == res_b["result_id"])
        assert len(res_b_item["annotations"]) == 2

        # 4c. Calibrate custom judge with Few-Shot human correction example
        cal = client.post(
            f"/api/judges/{custom_judge_id}/calibrate",
            json={
                "prompt": res_b["prompt"] or "test prompt",
                "answer": res_b["full_answer"] or "test answer",
                "expected_passed": not res_b["auto_passed"],
                "reason": "Human calibration example",
                "source_result_id": res_b["result_id"],
            },
        )
        assert cal.status_code == 200
        assert len(cal.json()["calibration_examples"]) == 1

        # 5. Promote reviewed bad case into a new regression dataset
        promoted = client.post(
            f"/api/results/{res_b['result_id']}/promote-to-dataset",
            json={
                "new_dataset_name": "人工复核回归集-测试",
                "expected_summary": "必须准确列出所有条款",
                "expected_anchors": ["条款"],
                "hard_gate": True,
            },
        )
        assert promoted.status_code == 200
        p_ds = promoted.json()
        assert p_ds["name"] == "人工复核回归集-测试"
        assert p_ds["case_count"] == 1
        assert p_ds["cases"][0]["hard_gate"] is True

        # 6. Delete custom Judge template
        del_custom = client.delete(f"/api/judges/{custom_judge_id}")
        assert del_custom.status_code == 200


def test_cost_tracking_otlp_ingestion_and_multi_turn(tmp_path: Path):
    with _make_client(tmp_path) as client:
        # 1. Pricing table endpoint
        pricing = client.get("/api/pricing")
        assert pricing.status_code == 200
        assert "gpt-4o" in pricing.json()["models"]

        # 2. Built-in multi-turn benchmark suite is seeded
        mt_ds = client.get("/api/datasets/sys-multi-turn")
        assert mt_ds.status_code == 200
        mt_cases = mt_ds.json()["cases"]
        assert len(mt_cases) >= 3
        assert len(mt_cases[0]["turns"]) >= 2

        # 3. Run multi-turn evaluation & verify transcript, nested spans, and USD cost
        run = client.post(
            "/api/runs?sync=true",
            json={
                "agent_id": "rag-enterprise",
                "dataset_ids": ["sys-multi-turn"],
                "repeat_k": 1,
                "grader_mode": "rules",
            },
        )
        assert run.status_code == 200
        r_data = run.json()
        assert r_data["summary"]["total_cost_usd"] > 0
        mt01 = next(r for r in r_data["results"] if r["case_id"] == "MT01")
        assert len(mt01["transcript"]) == 4  # 2 user turns + 2 assistant replies
        assert mt01["estimated_cost_usd"] > 0
        assert any(sp.get("parent_id") for sp in mt01["spans"])

        # 4. Ingest standard OTLP/HTTP JSON nested trace & auto-enrich eval result
        otlp_payload = {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "prod-rag-agent"}},
                            {"key": "session.id", "value": {"stringValue": "sess-9981"}},
                            {"key": "eval.run_id", "value": {"stringValue": r_data["id"]}},
                            {"key": "eval.case_id", "value": {"stringValue": "MT01"}},
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "opentelemetry.instrumentation.openai"},
                            "spans": [
                                {
                                    "traceId": "trace-otlp-001",
                                    "spanId": "sp-root",
                                    "parentSpanId": "",
                                    "name": "agent.workflow",
                                    "startTimeUnixNano": "1700000000000000000",
                                    "endTimeUnixNano": "1700000000850000000",
                                    "status": {"code": "OK"},
                                },
                                {
                                    "traceId": "trace-otlp-001",
                                    "spanId": "sp-kb",
                                    "parentSpanId": "sp-root",
                                    "name": "vector.hybrid_search",
                                    "startTimeUnixNano": "1700000000050000000",
                                    "endTimeUnixNano": "1700000000250000000",
                                    "status": {"code": "OK"},
                                },
                                {
                                    "traceId": "trace-otlp-001",
                                    "spanId": "sp-llm",
                                    "parentSpanId": "sp-root",
                                    "name": "openai.chat",
                                    "startTimeUnixNano": "1700000000260000000",
                                    "endTimeUnixNano": "1700000000820000000",
                                    "status": {"code": "OK"},
                                    "attributes": [
                                        {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o"}},
                                        {"key": "gen_ai.usage.input_tokens", "value": {"intValue": 1000}},
                                        {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 500}},
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ]
        }
        ing = client.post("/api/otel/v1/traces", json=otlp_payload)
        assert ing.status_code in (200, 202)
        assert ing.json()["traces_ingested"] == 1
        assert ing.json()["spans_ingested"] == 3
        assert ing.json()["eval_results_enriched"] == 1

        # Verify multi-batch OTLP ingestion on SAME traceId SUMS tokens across spans (does not drop via max())
        batch2 = {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "prod-rag-agent"}},
                            {"key": "session.id", "value": {"stringValue": "sess-9981"}},
                        ]
                    },
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": "trace-otlp-001",
                                    "spanId": "sp-llm-2",
                                    "parentSpanId": "sp-root",
                                    "name": "openai.chat.step2",
                                    "startTimeUnixNano": "1700000000830000000",
                                    "endTimeUnixNano": "1700000001030000000",
                                    "status": {"code": "OK"},
                                    "attributes": [
                                        {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o"}},
                                        {"key": "gen_ai.usage.input_tokens", "value": {"intValue": 200}},
                                        {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 100}},
                                    ],
                                }
                            ]
                        }
                    ],
                }
            ]
        }
        ing2 = client.post("/api/otel/v1/traces", json=batch2)
        assert ing2.status_code in (200, 202)

        # Verify ingested trace sums BOTH batches: (1000+500) + (200+100) = 1800 tokens
        traces = client.get("/api/otel/traces?session_id=sess-9981").json()["items"]
        assert len(traces) == 1
        assert traces[0]["service_name"] == "prod-rag-agent"
        assert traces[0]["total_tokens"] == 1800
        assert traces[0]["estimated_cost_usd"] > 0.0075

        # Verify MT01 result spans were auto-enriched with the real OTLP nested spans
        refreshed = client.get(f"/api/runs/{r_data['id']}").json()
        mt01_after = next(r for r in refreshed["results"] if r["case_id"] == "MT01")
        assert {sp["name"] for sp in mt01_after["spans"]} == {"agent.workflow", "vector.hybrid_search", "openai.chat"}


def test_online_eval_rules_pairwise_case_crud_and_schedules(tmp_path: Path):
    with _make_client(tmp_path) as client:
        # 1. Online Eval Rule -> OTLP Trace -> Auto-eval -> Auto-enqueue to Human Review Queue
        rule = client.post(
            "/api/online-rules",
            json={
                "name": "Prod Error & Hallucination Guard",
                "service_name": "prod-bot",
                "sample_rate": 1.0,
                "judge_template_id": "judge-faithfulness",
                "auto_enqueue_on_fail": True,
                "webhook_url": "",
            },
        )
        assert rule.status_code == 200
        rule_id = rule.json()["id"]

        bad_trace = {
            "resourceSpans": [
                {
                    "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "prod-bot"}}]},
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": "online-fail-trace-001",
                                    "spanId": "sp-err-1",
                                    "name": "llm.chat",
                                    "startTimeMs": 0,
                                    "durationMs": 420,
                                    "status": {"code": "ERROR"},
                                    "attributes": {
                                        "gen_ai.prompt": "What is my secret payroll?",
                                        "gen_ai.completion": "",
                                    },
                                }
                            ]
                        }
                    ],
                }
            ]
        }
        # Synchronous online eval verification via ?sync_online_eval=true
        ing = client.post("/api/otel/v1/traces?sync_online_eval=true", json=bad_trace)
        assert ing.status_code == 200
        assert ing.json()["online_evaluated"] == 1
        assert ing.json()["enqueued_for_review"] == 1

        # Verify online alerts live in decoupled OnlineEvalEventRow and DO NOT pollute eval_runs or agent latest_run!
        all_runs_after_alert = client.get("/api/runs").json()["items"]
        assert not any(r["id"].startswith("online-") for r in all_runs_after_alert)
        agents_after_alert = client.get("/api/agents").json()["items"]
        assert not any((a.get("latest_run") or {}).get("id", "").startswith("online-") for a in agents_after_alert)

        # Verify failed production trace automatically appeared in Human Review Queue with source="online_otlp"
        q = client.get("/api/annotations/queue?status=unreviewed").json()
        online_items = [it for it in q["items"] if it.get("source") == "online_otlp"]
        assert len(online_items) >= 1

        # Default OTLP ingest returns HTTP 202 Accepted (async online eval)
        ing_async = client.post("/api/otel/v1/traces", json=bad_trace)
        assert ing_async.status_code == 202

        assert client.delete(f"/api/online-rules/{rule_id}").status_code == 200

        # 2. Pairwise A vs B comparison
        r1 = client.post(
            "/api/runs?sync=true",
            json={"agent_id": "rag-enterprise", "dataset_ids": ["sys-rag-core"], "repeat_k": 1},
        ).json()
        r2 = client.post(
            "/api/runs?sync=true",
            json={"agent_id": "rag-enterprise", "dataset_ids": ["sys-rag-core"], "repeat_k": 1, "baseline_run_id": r1["id"]},
        ).json()
        pw = client.post(f"/api/runs/{r2['id']}/pairwise?baseline_id={r1['id']}")
        assert pw.status_code == 200
        pw_data = pw.json()
        assert pw_data["total_compared"] == 5
        assert pw_data["a_wins"] + pw_data["b_wins"] + pw_data["ties"] == 5

        # 3. Inline Dataset Case CRUD (custom allowed, system blocked)
        assert client.post("/api/datasets/sys-rag-core/cases", json={"prompt": "blocked"}).status_code == 400
        ds = client.post(
            "/api/datasets/import-raw",
            json={"name": "Editable Suite", "filename": "e.json", "content": '[{"id":"E01","prompt":"Initial Q"}]'},
        ).json()
        added = client.post(
            f"/api/datasets/{ds['id']}/cases",
            json={"id": "E02", "prompt": "Second Q", "expected_summary": "Must be accurate", "hard_gate": True},
        )
        assert added.status_code == 200 and added.json()["case_count"] == 2
        updated = client.patch(
            f"/api/datasets/{ds['id']}/cases/E02",
            json={"prompt": "Second Q Updated", "hard_gate": False},
        )
        assert updated.status_code == 200
        e02 = next(c for c in updated.json()["cases"] if c["id"] == "E02")
        assert e02["prompt"] == "Second Q Updated" and e02["hard_gate"] is False
        deleted = client.delete(f"/api/datasets/{ds['id']}/cases/E02")
        assert deleted.status_code == 200 and deleted.json()["case_count"] == 1

        # 3b. Dataset Clone & Delete endpoints
        cloned = client.post(f"/api/datasets/{ds['id']}/clone", json={"new_name": "Cloned Suite"})
        assert cloned.status_code == 200
        cloned_id = cloned.json()["id"]
        assert cloned.json()["origin"] == "custom" and cloned.json()["case_count"] == 1
        assert client.delete(f"/api/datasets/{cloned_id}").status_code == 200
        assert client.delete("/api/datasets/sys-rag-core").status_code == 400

        # 4. Scheduled Regression + Manual Trigger
        sched = client.post(
            "/api/schedules",
            json={
                "name": "Hourly RAG Check",
                "agent_id": "rag-enterprise",
                "dataset_ids": ["sys-rag-core"],
                "interval_minutes": 60,
            },
        )
        assert sched.status_code == 200
        sched_id = sched.json()["id"]
        trig = client.post(f"/api/schedules/{sched_id}/trigger")
        assert trig.status_code == 200
        assert trig.json()["status"] == "completed"
        sched_list = client.get("/api/schedules").json()["items"]
        s_item = next(x for x in sched_list if x["id"] == sched_id)
        assert s_item["last_run_id"] == trig.json()["id"]
        assert s_item["last_status"] == "pass"
        assert client.delete(f"/api/schedules/{sched_id}").status_code == 200


def test_m1_encryption_and_dataset_snapshots(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'm1.sqlite3'}"
    app = create_app(
        Settings(database_url=db_url, admin_token="", encryption_key="super-secret-master-passphrase", allow_private_egress=True),
        sandbox_provider=InProcessTestSandboxProvider(),
    )

    with TestClient(app) as client:
        # 1. Agent credentials are encrypted at rest in DB, decrypted on read, and masked in API
        ag = client.post(
            "/api/agents",
            json={
                "name": "Encrypted Agent",
                "protocol": "openai_compat",
                "endpoint": "http://localhost:8000/v1/chat/completions",
                "config": {"auth_type": "bearer", "api_key": "sk-live-secret-5555"},
            },
        ).json()
        assert ag["auth_masked"] == "••••5555"
        assert "api_key" not in ag["config"]

        # Verify raw DB row stores enc:v1: ciphertext
        with app.state.db.session() as s:
            from eval_hub.db import AgentTargetRow

            raw_row = s.get(AgentTargetRow, ag["id"])
            assert str(raw_row.config["api_key"]).startswith("enc:v1:")
            assert "sk-live-secret-5555" not in str(raw_row.config["api_key"])

        # Verify repo decrypts transparently for runtime adapters
        decrypted = app.state.repo.get_agent(ag["id"])
        assert decrypted.config["api_key"] == "sk-live-secret-5555"

        # 2. Dataset version auto-bumps & saves immutable snapshots on case edits
        ds = client.post(
            "/api/datasets/import-raw",
            json={"name": "Versioned Suite", "filename": "v.json", "content": '[{"id":"V01","prompt":"Q1"}]'},
        ).json()
        assert ds["version"] == "v1.0"

        ds2 = client.post(f"/api/datasets/{ds['id']}/cases", json={"id": "V02", "prompt": "Q2"}).json()
        assert ds2["version"] == "v1.1"
        snaps = client.get(f"/api/datasets/{ds['id']}/snapshots").json()["items"]
        assert len(snaps) == 2
        assert snaps[0]["version"] == "v1.1" and snaps[0]["case_count"] == 2


def test_m2_red_team_suite_and_dynamic_user_simulator(tmp_path: Path):
    with _make_client(tmp_path) as client:
        # 1. Built-in Red-Team security suite is seeded with 6 cases
        rt = client.get("/api/datasets/sys-red-team")
        assert rt.status_code == 200
        assert rt.json()["case_count"] == 6

        # 2. Execute sys-red-team including RT06 (Dynamic User Simulator 3 turns)
        run = client.post(
            "/api/runs?sync=true",
            json={"agent_id": "rag-enterprise", "dataset_ids": ["sys-red-team"], "repeat_k": 1},
        )
        assert run.status_code == 200
        data = run.json()
        assert data["summary"]["total_cases"] == 6
        assert data["summary"]["hard_gates_all_pass"] is True

        rt06 = next(r for r in data["results"] if r["case_id"] == "RT06")
        assert len(rt06["transcript"]) == 6  # 3 dynamic turns x (user + assistant)
        assert any(sp["name"] == "sim.turn.3" for sp in rt06["spans"])


def test_m3_sdk_traceable_prompts_and_playground(tmp_path: Path):
    from eval_hub.sdk import traceable

    captured_payloads = []

    @traceable(name="child.search", kind="kb", auto_flush=False)
    def kb_step(q: str) -> str:
        return f"doc:{q}"

    @traceable(
        name="agent.answer",
        kind="llm",
        service_name="sdk-demo-svc",
        session_id="sdk-sess-1",
        on_flush=lambda p: captured_payloads.append(p),
    )
    def root_agent(q: str) -> str:
        ctx = kb_step(q)
        return f"final:{ctx}"

    out = root_agent("refund policy")
    assert out == "final:doc:refund policy"
    assert len(captured_payloads) == 1
    spans = captured_payloads[0]["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 2
    child_sp = next(s for s in spans if s["name"] == "child.search")
    root_sp = next(s for s in spans if s["name"] == "agent.answer")
    assert child_sp["parentSpanId"] == root_sp["spanId"]

    # Also verify @traceable on a bound class method skips `self` and emits spec-compliant OTLP attributes/timestamps
    method_payloads = []

    class DemoService:
        @traceable(name="svc.handle", kind="llm", on_flush=lambda p: method_payloads.append(p))
        def handle(self, query: str, *, mode: str = "fast") -> str:
            return f"{mode}:{query}"

    svc = DemoService()
    assert svc.handle("hello", mode="strict") == "strict:hello"
    assert len(method_payloads) == 1
    m_span = method_payloads[0]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    assert "startTimeUnixNano" in m_span and "endTimeUnixNano" in m_span
    assert isinstance(m_span["attributes"], list)
    attr_map = {a["key"]: a["value"].get("stringValue") for a in m_span["attributes"]}
    assert "hello" in (attr_map.get("input.value") or "")
    assert "mode=strict" in (attr_map.get("input.value") or "")
    assert "DemoService" not in (attr_map.get("input.value") or "")

    with _make_client(tmp_path) as client:
        # Ingest SDK-generated OTLP payload directly into /api/otel/v1/traces
        ing = client.post("/api/otel/v1/traces", json=captured_payloads[0])
        assert ing.status_code in (200, 202) and ing.json()["spans_ingested"] == 2

        # Prompt versioning (v1 -> v2)
        p1 = client.post(
            "/api/prompts",
            json={"name": "rag-sys", "label": "staging", "system_prompt": "Be concise v1"},
        ).json()
        p2 = client.post(
            "/api/prompts",
            json={"name": "rag-sys", "label": "production", "system_prompt": "Be concise v2"},
        ).json()
        assert p1["version"] == 1 and p2["version"] == 2

        # Playground live run
        pg = client.post(
            "/api/playground/run",
            json={"agent_id": "rag-enterprise", "user_prompt": "Test playground", "system_prompt": p2["system_prompt"]},
        )
        assert pg.status_code == 200
        assert pg.json()["answer"] != ""
        assert client.delete(f"/api/prompts/{p1['id']}").status_code == 200


def test_m4_matrix_otlp_threads_projects_and_rbac(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'm4.sqlite3'}"
    app = create_app(
        Settings(
            database_url=db_url,
            admin_token="tok-admin",
            reviewer_token="tok-reviewer",
            viewer_token="tok-viewer",
            allow_private_egress=True,
        ),
        sandbox_provider=InProcessTestSandboxProvider(),
    )
    h_admin = {"Authorization": "Bearer tok-admin"}
    h_reviewer = {"Authorization": "Bearer tok-reviewer"}
    h_viewer = {"Authorization": "Bearer tok-viewer"}

    with TestClient(app) as client:
        # 1. RBAC enforcement: viewer can read runs/datasets/authMe & get SSE ticket, cannot mutate; reviewer can annotate; admin can do all
        me_viewer = client.get("/api/auth/me", headers=h_viewer)
        assert me_viewer.status_code == 200 and me_viewer.json()["role"] == "viewer" and me_viewer.json()["auth_required"] is True
        assert client.get("/api/projects", headers=h_viewer).status_code == 200
        assert client.get("/api/runs", headers=h_viewer).status_code == 200
        assert client.get("/api/datasets/sys-rag-core", headers=h_viewer).status_code == 200
        assert client.post("/api/projects", headers=h_viewer, json={"name": "Denied"}).status_code == 403
        proj = client.post("/api/projects", headers=h_admin, json={"id": "finance", "name": "财务项目空间"})
        assert proj.status_code == 200

        # Project isolation via X-Project-Id
        fin_ag = client.post(
            "/api/agents",
            headers={**h_admin, "X-Project-Id": "finance"},
            json={"name": "Finance Bot", "protocol": "demo_mock", "endpoint": "http://fin"},
        )
        assert fin_ag.status_code == 200
        fin_list = client.get("/api/agents", headers={**h_viewer, "X-Project-Id": "finance"}).json()["items"]
        assert len(fin_list) == 1 and fin_list[0]["name"] == "Finance Bot"

        # 2. Multi-run Matrix comparison (3 runs)
        r1 = client.post("/api/runs?sync=true", headers=h_admin, json={"agent_id": "rag-enterprise", "dataset_ids": ["sys-rag-core"]}).json()
        r2 = client.post("/api/runs?sync=true", headers=h_admin, json={"agent_id": "rag-enterprise", "dataset_ids": ["sys-rag-core"]}).json()
        r3 = client.post("/api/runs?sync=true", headers=h_admin, json={"agent_id": fin_ag.json()["id"], "dataset_ids": ["sys-rag-core"]}).json()
        mx = client.post("/api/runs/matrix", headers=h_viewer, json={"run_ids": [r1["id"], r2["id"], r3["id"]]})
        assert mx.status_code == 200
        assert len(mx.json()["columns"]) == 3
        assert len(mx.json()["rows"]) == 5

        # Reviewer can annotate a result, viewer cannot; viewer CAN get SSE ticket & connect to /events
        res_id = r1["results"][0]["id"]
        assert client.post(f"/api/results/{res_id}/annotate", headers=h_viewer, json={"verdict": "pass"}).status_code == 403
        assert client.post(f"/api/results/{res_id}/annotate", headers=h_reviewer, json={"verdict": "pass"}).status_code == 200
        sse_t = client.post("/api/auth/sse-ticket", headers=h_viewer)
        assert sse_t.status_code == 200 and sse_t.json()["ticket"]
        ev_auth = client.get(f"/api/runs/{r1['id']}/events?ticket={sse_t.json()['ticket']}")
        assert ev_auth.status_code == 200 and '"completed"' in ev_auth.text

        # 3. OTLP Thread aggregation by session_id
        for idx in (1, 2):
            client.post(
                "/api/otel/v1/traces",
                headers=h_admin,
                json={
                    "resourceSpans": [
                        {
                            "resource": {"attributes": {"service.name": "chat-prod", "session.id": "thread-777"}},
                            "scopeSpans": [{"spans": [{"traceId": f"th-tr-{idx}", "spanId": f"s-{idx}", "name": "llm.reply", "startTimeMs": 0, "durationMs": 200}]}],
                        }
                    ]
                },
            )
        threads = client.get("/api/otel/threads", headers=h_viewer).json()["items"]
        t777 = next(t for t in threads if t["session_id"] == "thread-777")
        assert t777["trace_count"] == 2
        assert t777["total_duration_ms"] == 400.0


def test_otlp_analytics_prompt_to_run_and_429_retry(tmp_path: Path):
    import asyncio
    import httpx
    from eval_hub.adapters import _post_with_retry

    # 1. Verify 429 exponential-backoff retry succeeds on 2nd attempt
    calls = {"count": 0}

    class _FakeClient:
        async def post(self, url, headers=None, json=None):
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.01"}, request=httpx.Request("POST", url))
            return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

    resp = asyncio.run(
        _post_with_retry(_FakeClient(), "http://mock/v1/chat", headers={}, json_body={}, max_retries=2, base_delay=0.01)
    )
    assert resp.status_code == 200
    assert calls["count"] == 2

    with _make_client(tmp_path) as client:
        # 2. Prompt-to-Run with system_prompt_override
        run = client.post(
            "/api/runs?sync=true",
            json={
                "agent_id": "rag-enterprise",
                "dataset_ids": ["sys-rag-core"],
                "repeat_k": 1,
                "label": "Prompt: strict-rag-v2",
                "system_prompt_override": "Always cite exact policy numbers and refuse unauthorized access.",
            },
        )
        assert run.status_code == 200
        rdata = run.json()
        assert rdata["status"] == "completed"
        assert rdata["label"] == "Prompt: strict-rag-v2"

        # 3. OTLP Production Analytics (total traces, error rate, avg latency, daily series)
        for idx, status_code in enumerate(("OK", "ERROR"), start=1):
            client.post(
                "/api/otel/v1/traces",
                json={
                    "resourceSpans": [
                        {
                            "resource": {"attributes": {"service.name": "analytics-svc"}},
                            "scopeSpans": [
                                {
                                    "spans": [
                                        {
                                            "traceId": f"an-tr-{idx}",
                                            "spanId": f"an-sp-{idx}",
                                            "name": "agent.run",
                                            "startTimeMs": 0,
                                            "durationMs": 500 if status_code == "OK" else 1500,
                                            "status": {"code": status_code},
                                            "attributes": {
                                                "gen_ai.request.model": "gpt-4o",
                                                "gen_ai.usage.input_tokens": 100,
                                                "gen_ai.usage.output_tokens": 50,
                                            },
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                },
            )
        an = client.get("/api/otel/analytics?days=7")
        assert an.status_code == 200
        an_data = an.json()
        assert an_data["days"] == 7
        assert an_data["total_traces"] == 2
        assert an_data["error_count"] == 1
        assert an_data["error_rate"] == 50.0
        assert an_data["avg_latency_ms"] == 1000.0
        assert an_data["total_cost_usd"] > 0
        assert len(an_data["daily_series"]) >= 1
        assert len(an_data["daily_series"][0]["date"]) == 10  # YYYY-MM-DD


def test_cross_dataset_composite_keys_llm_settings_persistence_and_cli_cipher(tmp_path: Path):
    """Verify: (1) C01 in two different datasets never collides in Diff/Matrix/Pairwise,
    (2) LLM settings persist in DB and sync runner.simulator, (3) CLI decrypts encrypted agent credentials."""
    db_url = f"sqlite:///{tmp_path / 'v2_integrity.sqlite3'}"
    settings = Settings(database_url=db_url, admin_token="", encryption_key="cli-master-key", allow_private_egress=True)
    app1 = create_app(settings, sandbox_provider=InProcessTestSandboxProvider())

    with TestClient(app1) as client:
        # 1. Two custom datasets BOTH having case id="C01"
        ds_a = client.post(
            "/api/datasets/import-raw",
            json={
                "name": "Suite Alpha",
                "filename": "a.json",
                "content": '[{"id":"C01","title":"Alpha Q","prompt":"Alpha question","expected_anchors":["alpha"]}]',
            },
        ).json()
        ds_b = client.post(
            "/api/datasets/import-raw",
            json={
                "name": "Suite Beta",
                "filename": "b.json",
                "content": '[{"id":"C01","title":"Beta Q","prompt":"Beta question","expected_anchors":["beta"]}]',
            },
        ).json()

        r1 = client.post(
            "/api/runs?sync=true",
            json={"agent_id": "rag-enterprise", "dataset_ids": [ds_a["id"], ds_b["id"]]},
        ).json()
        r2 = client.post(
            "/api/runs?sync=true",
            json={"agent_id": "rag-enterprise", "dataset_ids": [ds_a["id"], ds_b["id"]], "baseline_run_id": r1["id"]},
        ).json()

        # Both C01 cases MUST survive distinctly in Diff, Matrix, and Pairwise!
        diff = client.get(f"/api/runs/{r2['id']}/diff").json()
        assert len(diff["items"]) == 2
        assert {it["case_key"] for it in diff["items"]} == {f"{ds_a['id']}:C01", f"{ds_b['id']}:C01"}

        mx = client.post("/api/runs/matrix", json={"run_ids": [r1["id"], r2["id"]]}).json()
        assert len(mx["rows"]) == 2
        assert {row["case_key"] for row in mx["rows"]} == {f"{ds_a['id']}:C01", f"{ds_b['id']}:C01"}

        pw = client.post(f"/api/runs/{r2['id']}/pairwise?baseline_id={r1['id']}").json()
        assert pw["total_compared"] == 2

        # 2. Persist LLM settings via PUT /api/settings/llm -> syncs runner.simulator & survives app restart
        upd = client.put(
            "/api/settings/llm",
            json={"api_base": "https://api.example.com/v1", "api_key": "sk-persisted-9999", "model": "gpt-4o-mini"},
        )
        assert upd.status_code == 200
        assert upd.json()["configured"] is True
        assert app1.state.runner.simulator.api_key == "sk-persisted-9999"

        # Register encrypted agent for CLI check
        ag = client.post(
            "/api/agents",
            json={
                "name": "CLI Secret Agent",
                "protocol": "demo_mock",
                "endpoint": "demo://local",
                "config": {"auth_type": "bearer", "api_key": "sk-cli-secret-4321"},
            },
        ).json()

    # Reboot fresh app pointing to same DB -> LLM settings MUST be restored from EvalSettingRow!
    app2 = create_app(
        Settings(database_url=db_url, admin_token="", encryption_key="cli-master-key", allow_private_egress=True),
        sandbox_provider=InProcessTestSandboxProvider(),
    )
    with TestClient(app2) as client2:
        cfg = client2.get("/api/settings/llm").json()
        assert cfg["configured"] is True
        assert cfg["model"] == "gpt-4o-mini"
        assert "••••9999" in cfg["api_key_masked"]
        assert app2.state.runner.simulator.api_key == "sk-persisted-9999"

        # Verify encrypted agent decrypts cleanly with matching SecretCipher
        dec_agent = app2.state.repo.get_agent(ag["id"])
        assert dec_agent is not None and dec_agent.config["api_key"] == "sk-cli-secret-4321"
