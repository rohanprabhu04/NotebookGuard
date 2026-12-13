"""Phase 1 tests: sandbox/runner.py unit tests and real container execution across fixtures."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import nbformat
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SANDBOX_DIR = REPO_ROOT / "sandbox"
BENCHMARKS_DIR = REPO_ROOT / "benchmarks"
NOTEBOOKS_DIR = BENCHMARKS_DIR / "notebooks"
GROUND_TRUTH_DIR = BENCHMARKS_DIR / "ground_truth"

if str(SANDBOX_DIR) not in sys.path:
    sys.path.insert(0, str(SANDBOX_DIR))

import runner  # noqa: E402

SANDBOX_IMAGE = "notebookguard-sandbox:dev"


def _docker_available() -> bool:
    try:
        res = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _run_container_runner(
    tmp_path: Path,
    notebook_bytes: bytes,
    *,
    data_files: dict[str, Path] | None = None,
    cell_timeout: int = 20,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any], nbformat.NotebookNode]:
    inputs_dir = tmp_path / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    if data_files:
        for rel, src in data_files.items():
            dest = inputs_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)

    nb_file = tmp_path / "input.ipynb"
    nb_file.write_bytes(notebook_bytes)

    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=256m",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--memory=2g",
        "--cpus=2",
        "--pids-limit=128",
        "-v",
        f"{inputs_dir}:/workspace:ro",
        "-v",
        f"{nb_file}:/work/input.ipynb:ro",
        "-v",
        f"{out_dir}:/work/out:rw",
        SANDBOX_IMAGE,
        "--input",
        "/work/input.ipynb",
        "--output-notebook",
        "/work/out/executed.ipynb",
        "--output-result",
        "/work/out/result.json",
        "--workdir",
        "/workspace",
        "--cell-timeout",
        str(cell_timeout),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    result_path = out_dir / "result.json"
    exec_nb_path = out_dir / "executed.ipynb"
    assert result_path.is_file(), f"Missing result.json. STDOUT={proc.stdout} STDERR={proc.stderr}"
    assert exec_nb_path.is_file(), f"Missing executed.ipynb. STDOUT={proc.stdout} STDERR={proc.stderr}"
    result_json = json.loads(result_path.read_text(encoding="utf-8"))
    exec_nb = nbformat.reads(exec_nb_path.read_text(encoding="utf-8"), as_version=4)
    return proc, result_json, exec_nb


# ---------------------------------------------------------------------------
# Unit tests (no Docker required)
# ---------------------------------------------------------------------------


def test_clean_text_strips_ansi_control_and_truncates() -> None:
    raw = "\x1b[0;31mNameError\x1b[0m: bad\x07\x00value"
    assert runner._clean_text(raw, 100) == "NameError: badvalue"

    long_text = "x" * 100
    truncated = runner._clean_text(long_text, 40)
    assert len(truncated) <= 40
    assert truncated.endswith("... [truncated]")


def test_extract_output_excerpt_ignores_unsafe_mimes() -> None:
    outputs = [
        {"output_type": "display_data", "data": {"text/html": "<script>alert(1)</script>"}},
        {"output_type": "stream", "name": "stdout", "text": ["line1\n", "line2\n"]},
        {"output_type": "execute_result", "data": {"text/plain": "42", "image/svg+xml": "<svg/>"}},
    ]
    excerpt = runner._extract_output_excerpt(outputs)
    assert excerpt == "line1\nline2\n\n42"
    assert runner._extract_output_excerpt([{"output_type": "display_data", "data": {"text/html": "<b>x</b>"}}]) is None


def test_execute_notebook_handles_malformed_json_and_zero_code_cells(tmp_path: Path) -> None:
    bad_nb = tmp_path / "bad.ipynb"
    bad_nb.write_text("{not valid json", encoding="utf-8")
    out_nb = tmp_path / "out.ipynb"
    out_res = tmp_path / "res.json"

    payload, code = runner.execute_notebook(bad_nb, out_nb, out_res, workdir=tmp_path)
    assert code == 2
    assert payload["status"] == "error"
    assert "Invalid input notebook" in payload["error"]
    assert out_res.is_file()

    md_only = nbformat.v4.new_notebook(cells=[nbformat.v4.new_markdown_cell("# Title")])
    md_path = tmp_path / "md.ipynb"
    md_path.write_text(nbformat.writes(md_only), encoding="utf-8")
    out_nb2 = tmp_path / "out2.ipynb"
    out_res2 = tmp_path / "res2.json"

    payload2, code2 = runner.execute_notebook(md_path, out_nb2, out_res2, workdir=tmp_path)
    assert code2 == 0
    assert payload2["status"] == "passed"
    assert payload2["total_code_cells"] == 0
    assert payload2["completed_code_cells"] == 0
    assert payload2["cells"] == []
    assert out_nb2.is_file()


def test_main_rejects_non_positive_timeout() -> None:
    assert runner.main(["--cell-timeout", "0"]) == 2


# ---------------------------------------------------------------------------
# Docker execution tests against built notebookguard-sandbox:dev
# ---------------------------------------------------------------------------


@pytest.mark.docker
@pytest.mark.parametrize(
    "fixture_id",
    [
        "01_working",
        "02_undefined_variable",
        "03_wrong_order",
        "04_hardcoded_path",
        "05_missing_dependency",
    ],
)
def test_runner_in_docker_matches_baseline_ground_truth(tmp_path: Path, fixture_id: str) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    gt = json.loads((GROUND_TRUTH_DIR / f"{fixture_id}.json").read_text(encoding="utf-8"))
    nb_bytes = (NOTEBOOKS_DIR / f"{fixture_id}.ipynb").read_bytes()
    data_files = {
        sf["staged_relative_path"]: REPO_ROOT / sf["source_path"]
        for sf in gt["supporting_files"]
    }

    proc, result, exec_nb = _run_container_runner(tmp_path, nb_bytes, data_files=data_files)
    assert proc.returncode == 0, f"STDERR={proc.stderr}"

    expected = gt["expected_baseline_execution"]
    assert result["status"] == expected["status"]
    assert result["total_code_cells"] == expected["total_code_cells"]
    assert result["completed_code_cells"] == expected["completed_code_cells"]
    assert result["failed_cell_id"] == expected["failed_cell_id"]
    assert result["duration_ms"] >= 0

    if expected["error_type"] is not None:
        assert expected["error_type"] in (result["error"] or "")

    # Verify per-cell statuses and that saved outputs on failing/not_run cells were cleared
    cells_by_id = {c["cell_id"]: c for c in result["cells"]}
    if expected["failed_cell_id"] is not None:
        assert cells_by_id[expected["failed_cell_id"]]["status"] == "failed"

    if fixture_id == "02_undefined_variable":
        # Must NOT retain stale saved output "scaled_mean=7.00"
        c2_out = next(c for c in exec_nb.cells if c.get("id") == "c02_transform")
        assert all("scaled_mean=7.00" not in json.dumps(o) for o in c2_out.get("outputs", []))
    elif fixture_id == "03_wrong_order":
        assert cells_by_id["c03_split"]["status"] == "not_run"
        assert cells_by_id["c03_eval"]["status"] == "not_run"


@pytest.mark.docker
def test_runner_in_docker_repaired_hardcoded_path_passes_and_timeout_stops(tmp_path: Path) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    # 1. Repaired 04_hardcoded_path -> passes in fresh container
    orig_text = (NOTEBOOKS_DIR / "04_hardcoded_path.ipynb").read_text(encoding="utf-8")
    repaired_text = orig_text.replace("C:/Users/Alice/Documents/data.csv", "data/data.csv")
    data_files = {"data/data.csv": NOTEBOOKS_DIR / "data" / "data.csv"}

    proc, result, _ = _run_container_runner(
        tmp_path / "repaired", repaired_text.encode("utf-8"), data_files=data_files
    )
    assert proc.returncode == 0
    assert result["status"] == "passed"
    assert result["completed_code_cells"] == 2
    assert result["failed_cell_id"] is None

    # 2. Infinite/long sleep hits cell timeout and leaves next cell not_run
    nb_timeout = nbformat.v4.new_notebook(
        cells=[
            nbformat.v4.new_code_cell("import time\ntime.sleep(5)", id="c_slow"),
            nbformat.v4.new_code_cell("print('after')", id="c_after"),
        ]
    )
    proc_t, result_t, _ = _run_container_runner(
        tmp_path / "timeout",
        nbformat.writes(nb_timeout).encode("utf-8"),
        cell_timeout=1,
    )
    assert proc_t.returncode == 0
    assert result_t["status"] == "timeout"
    assert result_t["failed_cell_id"] == "c_slow"
    assert result_t["completed_code_cells"] == 0
    assert result_t["cells"][1]["status"] == "not_run"
