"""End-to-end REST API integration tests using mocked AI/Sandbox subsystems."""

from __future__ import annotations

import io
import zipfile

from app.schemas.dtos import (
    AIContext,
    AIProposal,
    AIResult,
    AIUsage,
    CellResult,
    Check,
    Execution,
    ExecutionControllerResult,
    ReplaceCellOperation,
    ResourceRef,
    Verification,
    Version,
)
from tests.conftest import make_ipynb_bytes


def test_full_vertical_slice_hardcoded_path_to_verified_report(
    make_test_env, sample_environment
):
    nb_bytes = make_ipynb_bytes(
        [
            ("markdown", "# Experiment\nLoad CSV and compute mean", None),
            ("code", "import pandas as pd\ndf = pd.read_csv('C:/Users/Alice/data.csv')\nmean_v = df['val'].mean()", {"id": "c_load", "execution_count": 1}),
        ]
    )

    def fake_get_env(profile: str):
        return sample_environment

    def fake_execute(version: Version, files: list[ResourceRef], profile: str = "cpu-ml", execution_id: str | None = None):
        assert execution_id is not None
        if version.parent_version_id is None:
            return ExecutionControllerResult(
                execution=Execution(
                    execution_id=execution_id,
                    version_id=version.version_id,
                    status="failed",
                    duration_ms=250,
                    total_code_cells=1,
                    completed_code_cells=0,
                    failed_cell_id="c_load",
                    error="FileNotFoundError: C:/Users/Alice/data.csv",
                    cells=[
                        CellResult(
                            cell_id="c_load",
                            status="failed",
                            duration_ms=250,
                            error="FileNotFoundError: C:/Users/Alice/data.csv",
                            output_excerpt=None,
                        )
                    ],
                    environment=sample_environment,
                )
            )
        return ExecutionControllerResult(
            execution=Execution(
                execution_id=execution_id,
                version_id=version.version_id,
                status="passed",
                duration_ms=180,
                total_code_cells=1,
                completed_code_cells=1,
                failed_cell_id=None,
                error=None,
                cells=[
                    CellResult(
                        cell_id="c_load",
                        status="passed",
                        duration_ms=180,
                        error=None,
                        output_excerpt="mean_v=2.0",
                    )
                ],
                environment=sample_environment,
            )
        )

    def fake_ai_analyze(ctx: AIContext) -> AIResult:
        hp_issue = next((i for i in ctx.static_findings if i.category == "hardcoded_path"), None)
        return AIResult(
            status="completed",
            summary="Replace hardcoded Windows path with staged data/data.csv.",
            proposals=[
                AIProposal(
                    existing_issue_id=hp_issue.issue_id if hp_issue else None,
                    category="hardcoded_path",
                    cell_id="c_load",
                    severity="high",
                    message="Use staged dataset path",
                    evidence=["FileNotFoundError in c_load"],
                    explanation="Use uploaded file at data/data.csv.",
                    assumptions=["Uploaded data.csv is the intended dataset."],
                    operations=[
                        ReplaceCellOperation(
                            op="replace_cell",
                            cell_id="c_load",
                            expected_source_sha256="model-placeholder-hash",
                            replacement_source="import pandas as pd\ndf = pd.read_csv('data/data.csv')\nmean_v = df['val'].mean()",
                        )
                    ],
                )
            ],
            warnings=[],
            usage=AIUsage(
                model="agnes-test",
                latency_ms=120,
                input_tokens=100,
                output_tokens=50,
                request_count=1,
            ),
        )

    def fake_verify(execution: Execution, baseline: Execution | None, issues, repairs, analysis_id: str | None = None):
        hp = next((i for i in issues if i.category == "hardcoded_path"), None)
        return Verification(
            version_id=execution.version_id,
            execution_id=execution.execution_id,
            baseline_execution_id=baseline.execution_id if baseline else None,
            execution_reproducibility="passed" if execution.status == "passed" else "failed",
            scientific_result_reproducibility="not_tested",
            checks=[
                Check(
                    check_id="chk-1",
                    issue_id=hp.issue_id if hp else None,
                    name="Dataset path",
                    status="passed" if execution.status == "passed" else "failed",
                    evidence=["Cell c_load completed"],
                )
            ],
        )

    _, client, worker, repo, storage = make_test_env(
        get_environment_fn=fake_get_env,
        execute_version_fn=fake_execute,
        ai_analyze_fn=fake_ai_analyze,
        verify_fn=fake_verify,
    )

    # 1. Health check
    h = client.get("/api/v1/health").get_json()
    assert h["success"] is True
    assert h["data"]["sandbox_available"] is True

    # 2. Upload notebook + dataset
    resp = client.post(
        "/api/v1/notebooks",
        data={
            "notebook": (io.BytesIO(nb_bytes), "exp.ipynb"),
            "files": [(io.BytesIO(b"val\n1\n2\n3\n"), "data.csv")],
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201
    nb = resp.get_json()["data"]
    nid = nb["notebook_id"]
    v1 = nb["original_version_id"]
    assert nb["files"][0]["relative_path"] == "data/data.csv"

    # 3. Analyze with baseline + AI
    ajob_resp = client.post(
        f"/api/v1/notebooks/{nid}/analyze",
        json={"version_id": v1, "run_baseline": True, "allow_ai": True},
    )
    assert ajob_resp.status_code == 202
    ajob_id = ajob_resp.get_json()["data"]["job_id"]
    assert worker.process_one_job() is True

    ajob = client.get(f"/api/v1/jobs/{ajob_id}").get_json()["data"]
    assert ajob["status"] == "completed"
    aid = ajob["result"]["analysis_id"]

    analysis = client.get(f"/api/v1/notebooks/{nid}/analysis?analysis_id={aid}").get_json()["data"]
    assert analysis["ai_status"] == "completed"
    assert analysis["baseline_execution_id"] is not None

    issues = client.get(f"/api/v1/notebooks/{nid}/issues?analysis_id={aid}").get_json()["data"]["issues"]
    repairs = client.get(f"/api/v1/notebooks/{nid}/repairs?analysis_id={aid}").get_json()["data"]["repairs"]
    assert len(repairs) == 1
    rid = repairs[0]["repair_id"]
    # Backend replaced model's placeholder hash with real UTF-8 source sha256
    assert repairs[0]["operations"][0]["expected_source_sha256"] != "model-placeholder-hash"
    assert any(i["status"] == "confirmed_failure" for i in issues)

    # 4. Review & apply repair -> creates v2 while v1/original stays intact
    patch_resp = client.patch(f"/api/v1/repairs/{rid}", json={"decision": "accepted"})
    assert patch_resp.status_code == 200
    assert patch_resp.get_json()["data"]["decision"] == "accepted"

    apply_resp = client.post(
        f"/api/v1/notebooks/{nid}/apply-repairs",
        json={"version_id": v1, "repair_ids": [rid]},
    )
    assert apply_resp.status_code == 201
    v2 = apply_resp.get_json()["data"]["version_id"]
    assert v2 != v1

    # Stale v1 apply fails with 409 STALE_VERSION
    stale_resp = client.post(
        f"/api/v1/notebooks/{nid}/apply-repairs",
        json={"version_id": v1, "repair_ids": [rid]},
    )
    assert stale_resp.status_code == 409
    assert stale_resp.get_json()["error"]["code"] == "STALE_VERSION"

    # 5. Execute v2
    ex_job_resp = client.post(f"/api/v1/notebooks/{nid}/execute", json={"version_id": v2})
    assert ex_job_resp.status_code == 202
    ex_job_id = ex_job_resp.get_json()["data"]["job_id"]
    assert worker.process_one_job() is True
    ex_job = client.get(f"/api/v1/jobs/{ex_job_id}").get_json()["data"]
    assert ex_job["status"] == "completed"
    eid = ex_job["result"]["execution_id"]

    # 6. Verification, Report, History, Downloads
    verif = client.get(
        f"/api/v1/notebooks/{nid}/verification?execution_id={eid}&analysis_id={aid}"
    ).get_json()["data"]
    assert verif["execution_reproducibility"] == "passed"
    assert verif["scientific_result_reproducibility"] == "not_tested"

    report = client.get(
        f"/api/v1/notebooks/{nid}/report?execution_id={eid}&analysis_id={aid}"
    ).get_json()["data"]
    assert report["baseline"]["status"] == "failed"
    assert report["execution"]["status"] == "passed"
    assert any(i["status"] == "resolved" for i in report["issues"])

    hist = client.get(f"/api/v1/notebooks/{nid}/history").get_json()["data"]
    assert len(hist["versions"]) == 2
    assert len(hist["executions"]) == 2

    dl_nb = client.get(f"/api/v1/notebooks/{nid}/download?version_id={v1}&artifact=notebook")
    assert dl_nb.status_code == 200
    assert dl_nb.data == nb_bytes  # Original bytes untouched!

    dl_html = client.get(
        f"/api/v1/notebooks/{nid}/download?execution_id={eid}&analysis_id={aid}&artifact=report"
    )
    assert dl_html.status_code == 200
    assert b"NotebookGuard Reproducibility Report" in dl_html.data

    dl_pkg = client.get(
        f"/api/v1/notebooks/{nid}/download?execution_id={eid}&analysis_id={aid}&artifact=package"
    )
    assert dl_pkg.status_code == 200
    with zipfile.ZipFile(io.BytesIO(dl_pkg.data)) as zf:
        names = set(zf.namelist())
        assert "report/report.html" in names
        assert "report/report.json" in names
        assert "environment/requirements_tested.txt" in names
        # Raw dataset must NOT be packaged by default
        assert not any(n.endswith("data.csv") for n in names)


def test_ai_outage_and_reanalyze_round_limit_and_error_envelopes(
    make_test_env, sample_environment
):
    nb_bytes = make_ipynb_bytes([("code", "print(undefined_x)", {"id": "c1"})])

    def failing_ai(ctx: AIContext) -> AIResult:
        raise RuntimeError("Agnes 503 upstream timeout")

    def failing_exec(version: Version, files, profile="cpu-ml", execution_id=None):
        return ExecutionControllerResult(
            execution=Execution(
                execution_id=execution_id or "e1",
                version_id=version.version_id,
                status="failed",
                duration_ms=50,
                total_code_cells=1,
                completed_code_cells=0,
                failed_cell_id="c1",
                error="NameError: name 'undefined_x' is not defined",
                cells=[CellResult(cell_id="c1", status="failed", duration_ms=50, error="NameError", output_excerpt=None)],
                environment=sample_environment,
            )
        )

    _, client, worker, _, _ = make_test_env(
        get_environment_fn=lambda _: sample_environment,
        execute_version_fn=failing_exec,
        ai_analyze_fn=failing_ai,
        ai_analyze_failure_fn=failing_ai,
    )

    # Validation errors on upload and analyze
    bad_up = client.post("/api/v1/notebooks", data={}, content_type="multipart/form-data")
    assert bad_up.status_code == 400
    assert bad_up.get_json()["error"]["code"] == "INVALID_REQUEST"

    dup_up = client.post(
        "/api/v1/notebooks",
        data={
            "notebook": (io.BytesIO(nb_bytes), "a.ipynb"),
            "files": [(io.BytesIO(b"1"), "x.csv"), (io.BytesIO(b"2"), "x.csv")],
        },
        content_type="multipart/form-data",
    )
    assert dup_up.status_code == 400

    nb = client.post(
        "/api/v1/notebooks",
        data={"notebook": (io.BytesIO(nb_bytes), "a.ipynb")},
        content_type="multipart/form-data",
    ).get_json()["data"]
    nid = nb["notebook_id"]
    v1 = nb["original_version_id"]

    # Non-boolean run_baseline rejected
    bad_an = client.post(
        f"/api/v1/notebooks/{nid}/analyze",
        json={"version_id": v1, "run_baseline": "yes", "allow_ai": False},
    )
    assert bad_an.status_code == 400

    # AI outage degrades gracefully with static findings intact
    ajob = client.post(
        f"/api/v1/notebooks/{nid}/analyze",
        json={"version_id": v1, "run_baseline": True, "allow_ai": True},
    ).get_json()["data"]
    assert worker.process_one_job() is True
    aid0 = client.get(f"/api/v1/jobs/{ajob['job_id']}").get_json()["data"]["result"]["analysis_id"]
    an0 = client.get(f"/api/v1/notebooks/{nid}/analysis?analysis_id={aid0}").get_json()["data"]
    assert an0["ai_status"] == "unavailable"
    eid0 = an0["baseline_execution_id"]
    issues0 = client.get(f"/api/v1/notebooks/{nid}/issues?analysis_id={aid0}").get_json()["data"]["issues"]
    assert any(i["category"] == "undefined_variable" for i in issues0)

    # Reanalyze round 1 and 2 succeed; round 3 hits 409 REPAIR_LIMIT
    curr_aid = aid0
    for _ in range(2):
        rjob = client.post(
            f"/api/v1/notebooks/{nid}/reanalyze",
            json={"analysis_id": curr_aid, "execution_id": eid0, "allow_ai": True},
        )
        assert rjob.status_code == 202
        assert worker.process_one_job() is True
        curr_aid = client.get(f"/api/v1/jobs/{rjob.get_json()['data']['job_id']}").get_json()["data"]["result"]["analysis_id"]

    limit_resp = client.post(
        f"/api/v1/notebooks/{nid}/reanalyze",
        json={"analysis_id": curr_aid, "execution_id": eid0, "allow_ai": True},
    )
    assert limit_resp.status_code == 409
    assert limit_resp.get_json()["error"]["code"] == "REPAIR_LIMIT"


def test_cross_notebook_isolation_not_ready_and_html_escaping(
    make_test_env, sample_environment
):
    nb1_bytes = make_ipynb_bytes([("code", "x = '<script>alert(1)</script>'", {"id": "c1"})])
    nb2_bytes = make_ipynb_bytes([("code", "y = 2", {"id": "c2"})])

    _, client, worker, repo, _ = make_test_env(
        get_environment_fn=lambda _: sample_environment,
        execute_version_fn=lambda v, f, profile="cpu-ml", execution_id=None: ExecutionControllerResult(
            execution=Execution(
                execution_id=execution_id or "e1",
                version_id=v.version_id,
                status="passed",
                duration_ms=10,
                total_code_cells=1,
                completed_code_cells=1,
                failed_cell_id=None,
                error=None,
                cells=[CellResult(cell_id="c1", status="passed", duration_ms=10, error=None, output_excerpt=None)],
                environment=sample_environment,
            )
        ),
    )

    n1 = client.post(
        "/api/v1/notebooks",
        data={"notebook": (io.BytesIO(nb1_bytes), "n1.ipynb")},
        content_type="multipart/form-data",
    ).get_json()["data"]
    n2 = client.post(
        "/api/v1/notebooks",
        data={"notebook": (io.BytesIO(nb2_bytes), "n2.ipynb")},
        content_type="multipart/form-data",
    ).get_json()["data"]

    assert len(client.get("/api/v1/notebooks").get_json()["data"]["notebooks"]) == 2
    assert client.get(f"/api/v1/notebooks/{n1['notebook_id']}/cells?version_id={n1['original_version_id']}").status_code == 200
    # Cross-notebook version rejected
    assert client.get(f"/api/v1/notebooks/{n2['notebook_id']}/cells?version_id={n1['original_version_id']}").status_code == 404

    ajob = client.post(
        f"/api/v1/notebooks/{n1['notebook_id']}/analyze",
        json={"version_id": n1["original_version_id"], "run_baseline": True, "allow_ai": False},
    ).get_json()["data"]
    assert worker.process_one_job() is True
    aid = client.get(f"/api/v1/jobs/{ajob['job_id']}").get_json()["data"]["result"]["analysis_id"]
    eid = client.get(f"/api/v1/notebooks/{n1['notebook_id']}/analysis?analysis_id={aid}").get_json()["data"]["baseline_execution_id"]

    # Cross-notebook analysis/report rejected
    assert client.get(f"/api/v1/notebooks/{n2['notebook_id']}/analysis?analysis_id={aid}").status_code == 404
    assert client.get(f"/api/v1/notebooks/{n2['notebook_id']}/report?execution_id={eid}&analysis_id={aid}").status_code == 404

    # Queued execution rejected as NOT_READY
    queued_ex = Execution(
        execution_id="ex-queued",
        version_id=n1["original_version_id"],
        status="queued",
        duration_ms=None,
        total_code_cells=1,
        completed_code_cells=0,
        failed_cell_id=None,
        error=None,
        cells=[],
        environment=None,
    )
    repo.save_execution(queued_ex)
    not_ready = client.get(
        f"/api/v1/notebooks/{n1['notebook_id']}/report?execution_id=ex-queued&analysis_id={aid}"
    )
    assert not_ready.status_code == 409
    assert not_ready.get_json()["error"]["code"] == "NOT_READY"

    # Execution GET endpoint & HTML escaping check
    ex_resp = client.get(f"/api/v1/executions/{eid}")
    assert ex_resp.status_code == 200
    html_resp = client.get(
        f"/api/v1/notebooks/{n1['notebook_id']}/download?execution_id={eid}&analysis_id={aid}&artifact=report"
    )
    assert html_resp.status_code == 200
    assert b"<script>alert(1)</script>" not in html_resp.data

