from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient

from eval_hub.api import create_app
from eval_hub.config import Settings


def _make_client(tmp_path: Path) -> TestClient:
    # Uses TEST_DATABASE_URL (real PostgreSQL in Docker acceptance) or isolated SQLite fallback
    db_url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path / 'test_eval.sqlite3'}")
    app = create_app(Settings(database_url=db_url, admin_token=""))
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
        assert len(system_suites) >= 4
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

        # 6. Eval Agent synthesizes targeted cases
        gen = client.post(
            "/api/eval-agent/generate-cases",
            json={"agent_id": new_agent_id, "focus": "Refund SLA + Privacy Guard", "count": 3},
        )
        assert gen.status_code == 200
        assert gen.json()["case_count"] == 3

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

        # 9. Root serves Atelier Web UI
        ui = client.get("/")
        assert ui.status_code == 200
        assert "评测中台" in ui.text
