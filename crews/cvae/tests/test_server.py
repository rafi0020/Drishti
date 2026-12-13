"""
tests/test_server.py — integration test suite for the FastAPI dashboard API.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from server.app import app


def test_system_meta():
    client = TestClient(app)
    r = client.get("/api/system")
    assert r.status_code == 200
    res = r.json()
    assert res["name"] == "CV Agent Ecosystem"
    assert "agents" in res
    assert "config" in res


def test_config_crud():
    client = TestClient(app)
    # Get current config
    r = client.get("/api/config")
    assert r.status_code == 200
    orig = r.json()["dry_run"]

    # Toggle
    r2 = client.post("/api/config", json={"dry_run": not orig})
    assert r2.status_code == 200
    assert r2.json()["dry_run"] == (not orig)

    # Restore
    client.post("/api/config", json={"dry_run": orig})


def test_runs_lifecycle():
    client = TestClient(app)
    # Start
    r = client.post("/api/runs", json={
        "brief": "Detect safety vest compliance in industrial bays, high throughput"
    })
    assert r.status_code == 200
    run_id = r.json()["id"]

    # Get
    r2 = client.get(f"/api/runs/{run_id}")
    assert r2.status_code == 200
    snapshot = r2.json()
    assert snapshot["id"] == run_id
    assert snapshot["brief"].startswith("Detect safety vest")

    # Reply (should fail if not awaiting input, but let's check validation)
    r3 = client.post(f"/api/runs/{run_id}/reply", json={"text": "approve"})
    # It could be 'running' or 'awaiting_input' depending on timing since start is in background thread.
    assert r3.status_code in {200, 409}

    # Delete
    r4 = client.delete(f"/api/runs/{run_id}")
    assert r4.status_code == 200

    r5 = client.get(f"/api/runs/{run_id}")
    assert r5.status_code == 404
