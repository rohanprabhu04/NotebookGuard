"""Phase 6 Gate 1 end-to-end integration test with real Flask API, JobWorker, Docker sandbox, and verifier."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app.config import Settings
from app.database.db import Database
from app.database.repository import Repository
from app.execution.environment_manager import clear_environment_cache
from app.schemas.dtos import (
    AIContext,
    AIProposal,
    AIResult,
    AIUsage,
    ReplaceCellOperation,
)
from app.services.orchestrator import Orchestrator
from app.services.storage_service import StorageService
from app.workers.job_worker import JobWorker


def _docker_available() -> bool:
    try:
        res = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.docker
def test_gate1_real_flask_worker_sandbox_and_verifier_vertical_slice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Full Gate 1 vertical slice on 04_hardcoded_path.ipynb + data.csv using real Docker & verify()."""
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    clear_environment_cache()
    db_path = tmp_path / "gate1.db"
    storage_root = tmp_path / "storage"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("STORAGE_ROOT", str(storage_root))
    monkeypatch.setenv("SANDBOX_IMAGE", "notebookguard-sandbox:dev")
    monkeypatch.setenv("CELL_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("RUN_TIMEOUT_SECONDS", "90")
    monkeypatch.setenv("AGNES_API_KEY", "")
    monkeypatch.setenv("AGNES_MODEL", "")

    cfg = Settings.from_env()
    db = Database(cfg.database_url)
    db.init_db()
    repo = Repository(db)
    storage = StorageService(cfg.storage_root)

    def deterministic_ai_proposal(ctx: AIContext) -> AIResult:
        hp = next(i for i in ctx.static_findings if i.category == "hardcoded_path")
        target_cell = next(c for c in ctx.cells if c.cell_id == hp.cell_id)
        fixed_src = target_cell.source.replace(
            "C:/Users/Alice/Documents/data.csv", "data/data.csv"
        )
        return AIResult(
            status="completed",
            summary="Replace hardcoded Windows path with staged data/data.csv.",
            proposals=[
                AIProposal(
                    existing_issue_id=hp.issue_id,
                    category="hardcoded_path",
                    cell_id=hp.cell_id,
                    severity="high",
                    message="Use staged dataset path data/data.csv",
                    evidence=["Runtime FileNotFoundError on hardcoded path"],
                    explanation="Use uploaded supporting file staged at data/data.csv.",
                    assumptions=["Uploaded data.csv is the intended input dataset."],
                    operations=[
                        ReplaceCellOperation(
                            op="replace_cell",
                            cell_id=hp.cell_id,
                            expected_source_sha256="placeholder",
                            replacement_source=fixed_src,
                        )
                    ],
                )
            ],
            warnings=[],
            usage=AIUsage(
                model="gate1-deterministic",
                latency_ms=1,
                input_tokens=10,
                output_tokens=10,
                request_count=1,
            ),
        )

    # Real get_environment, execute_version, and verify defaults are preserved!
    orch = Orchestrator(cfg, repo, storage, ai_analyze_fn=deterministic_ai_proposal)
    app = create_app(cfg, orchestrator=orch)
    app.config["TESTING"] = True
    client = app.test_client()
    worker = JobWorker(cfg, repo, orch)
    assert worker.startup_recovery() == 0

    # 1. Health endpoint must report real sandbox availability
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.get_json()["data"]["sandbox_available"] is True

    # 2. Upload 04_hardcoded_path.ipynb + data.csv
    nb_bytes = (REPO_ROOT / "benchmarks" / "notebooks" / "04_hardcoded_path.ipynb").read_bytes()
    csv_bytes = (REPO_ROOT / "benchmarks" / "notebooks" / "data" / "data.csv").read_bytes()

    up_resp = client.post(
        "/api/v1/notebooks",
        data={
            "notebook": (io.BytesIO(nb_bytes), "04_hardcoded_path.ipynb"),
            "files": [(io.BytesIO(csv_bytes), "data.csv")],
        },
        content_type="multipart/form-data",
    )
    assert up_resp.status_code == 201
    nb_data = up_resp.get_json()["data"]
    nid = nb_data["notebook_id"]
    v1 = nb_data["original_version_id"]
    orig_csv_sha = nb_data["files"][0]["sha256"]

    # 3. Analyze with real Docker baseline execution (expected failure at c04_load)
    an_job = client.post(
        f"/api/v1/notebooks/{nid}/analyze",
        json={"version_id": v1, "run_baseline": True, "allow_ai": True},
    )
    assert an_job.status_code == 202
    an_job_id = an_job.get_json()["data"]["job_id"]
    assert worker.process_one_job() is True

    an_job_state = client.get(f"/api/v1/jobs/{an_job_id}").get_json()["data"]
    assert an_job_state["status"] == "completed"
    aid = an_job_state["result"]["analysis_id"]

    analysis = client.get(f"/api/v1/notebooks/{nid}/analysis?analysis_id={aid}").get_json()["data"]
    base_eid = analysis["baseline_execution_id"]
    assert base_eid is not None
    base_exec = client.get(f"/api/v1/executions/{base_eid}").get_json()["data"]
    assert base_exec["status"] == "failed"
    assert base_exec["failed_cell_id"] == "c04_load"
    assert "FileNotFoundError" in (base_exec["error"] or "")

    issues = client.get(f"/api/v1/notebooks/{nid}/issues?analysis_id={aid}").get_json()["data"]["issues"]
    repairs = client.get(f"/api/v1/notebooks/{nid}/repairs?analysis_id={aid}").get_json()["data"]["repairs"]
    assert any(i["category"] == "hardcoded_path" and i["status"] == "confirmed_failure" for i in issues)
    assert len(repairs) == 1
    rid = repairs[0]["repair_id"]

    # 4. Reject then accept repair; verify original bytes & resource hashes stay intact
    rej_resp = client.patch(f"/api/v1/repairs/{rid}", json={"decision": "rejected"})
    assert rej_resp.status_code == 200
    assert client.get(f"/api/v1/notebooks/{nid}/download?version_id={v1}&artifact=notebook").data == nb_bytes

    acc_resp = client.patch(f"/api/v1/repairs/{rid}", json={"decision": "accepted"})
    assert acc_resp.status_code == 200

    apply_resp = client.post(
        f"/api/v1/notebooks/{nid}/apply-repairs",
        json={"version_id": v1, "repair_ids": [rid]},
    )
    assert apply_resp.status_code == 201
    v2 = apply_resp.get_json()["data"]["version_id"]
    assert v2 != v1

    # 5. Execute repaired v2 in real Docker sandbox & run real verify()
    ex_job = client.post(f"/api/v1/notebooks/{nid}/execute", json={"version_id": v2})
    assert ex_job.status_code == 202
    ex_job_id = ex_job.get_json()["data"]["job_id"]
    assert worker.process_one_job() is True

    ex_job_state = client.get(f"/api/v1/jobs/{ex_job_id}").get_json()["data"]
    assert ex_job_state["status"] == "completed"
    v2_eid = ex_job_state["result"]["execution_id"]

    v2_exec = client.get(f"/api/v1/executions/{v2_eid}").get_json()["data"]
    assert v2_exec["status"] == "passed"
    assert v2_exec["completed_code_cells"] == 2
    assert v2_exec["environment"]["network_enabled"] is False
    assert v2_exec["environment"]["resource_hashes"]["data/data.csv"] == orig_csv_sha

    # 6. Verification & Report checks
    verif = client.get(
        f"/api/v1/notebooks/{nid}/verification?execution_id={v2_eid}&analysis_id={aid}"
    ).get_json()["data"]
    assert verif["execution_reproducibility"] == "passed"
    assert verif["scientific_result_reproducibility"] == "not_tested"
    assert verif["baseline_execution_id"] == base_eid
    assert any(c["name"] == "Clean execution" and c["status"] == "passed" for c in verif["checks"])
    assert any("parity" in c["name"].lower() and c["status"] == "passed" for c in verif["checks"])
    hp_issue = next(i for i in issues if i["category"] == "hardcoded_path")
    assert any(c["issue_id"] == hp_issue["issue_id"] and c["status"] == "passed" for c in verif["checks"])

    report = client.get(
        f"/api/v1/notebooks/{nid}/report?execution_id={v2_eid}&analysis_id={aid}"
    ).get_json()["data"]
    assert report["baseline"]["status"] == "failed"
    assert report["execution"]["status"] == "passed"
    assert any(i["issue_id"] == hp_issue["issue_id"] and i["status"] == "resolved" for i in report["issues"])

    # 7. Download artifacts: original v1 untouched, HTML report, and ZIP package with real logs
    dl_v1 = client.get(f"/api/v1/notebooks/{nid}/download?version_id={v1}&artifact=notebook")
    assert dl_v1.status_code == 200
    assert dl_v1.data == nb_bytes

    dl_html = client.get(
        f"/api/v1/notebooks/{nid}/download?execution_id={v2_eid}&analysis_id={aid}&artifact=report"
    )
    assert dl_html.status_code == 200
    assert b"NotebookGuard Reproducibility Report" in dl_html.data

    dl_pkg = client.get(
        f"/api/v1/notebooks/{nid}/download?execution_id={v2_eid}&analysis_id={aid}&artifact=package"
    )
    assert dl_pkg.status_code == 200
    with zipfile.ZipFile(io.BytesIO(dl_pkg.data)) as zf:
        names = set(zf.namelist())
        assert "report/report.html" in names
        assert "report/report.json" in names
        assert "environment/requirements_tested.txt" in names
        assert "environment/environment.json" in names
        assert "logs/execution_logs.json" in names
        assert not any(n.endswith("data.csv") for n in names)
        logs_payload = json.loads(zf.read("logs/execution_logs.json").decode("utf-8"))
        assert logs_payload["status"] == "passed"
