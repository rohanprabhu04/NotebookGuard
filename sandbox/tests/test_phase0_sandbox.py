"""Phase 0 tests: benchmark fixtures, Dockerfile/requirements pinning, and Docker isolation checks."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import nbformat
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.engines.parser import parse_notebook_bytes  # noqa: E402

SANDBOX_DIR = REPO_ROOT / "sandbox"
BENCHMARKS_DIR = REPO_ROOT / "benchmarks"
NOTEBOOKS_DIR = BENCHMARKS_DIR / "notebooks"
GROUND_TRUTH_DIR = BENCHMARKS_DIR / "ground_truth"

EXPECTED_FIXTURES = (
    "01_working",
    "02_undefined_variable",
    "03_wrong_order",
    "04_hardcoded_path",
    "05_missing_dependency",
)

REQUIRED_SANDBOX_PACKAGES = {
    "nbformat",
    "nbclient",
    "ipykernel",
    "jupyter-client",
    "numpy",
    "pandas",
    "scipy",
    "scikit-learn",
    "matplotlib",
    "seaborn",
    "joblib",
}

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


# ---------------------------------------------------------------------------
# Unit tests: Dockerfile & pinned requirements
# ---------------------------------------------------------------------------


def _load_pinned_requirements() -> dict[str, str]:
    req_path = SANDBOX_DIR / "requirements.txt"
    assert req_path.is_file()

    pins: dict[str, str] = {}
    pin_re = re.compile(r"^([A-Za-z0-9_.-]+)==([A-Za-z0-9.+_-]+)$")
    for raw_line in req_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = pin_re.match(line)
        assert match is not None, f"Unpinned or invalid requirement line: {line!r}"
        pkg_norm = match.group(1).lower().replace("_", "-")
        pins[pkg_norm] = match.group(2)
    return pins


def test_sandbox_requirements_are_strictly_pinned() -> None:
    pins = _load_pinned_requirements()
    missing = REQUIRED_SANDBOX_PACKAGES - set(pins)
    assert not missing, f"Missing required sandbox packages: {sorted(missing)}"
    assert "xgboost" not in pins, "xgboost must remain absent for fixture 05_missing_dependency"


def test_dockerfile_hardening_policies() -> None:
    df_text = (SANDBOX_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.11-slim" in df_text
    assert "USER sandboxuser" in df_text
    assert 'ENTRYPOINT ["python", "/opt/notebookguard/runner.py"]' in df_text
    assert "MPLBACKEND=Agg" in df_text
    assert "AGNES_API_KEY" not in df_text
    assert "DATABASE_URL" not in df_text


# ---------------------------------------------------------------------------
# Unit tests: 5 Phase-0 baseline fixtures & ground truth
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fixture_id", EXPECTED_FIXTURES)
def test_baseline_fixture_valid_and_matches_ground_truth(fixture_id: str) -> None:
    nb_path = NOTEBOOKS_DIR / f"{fixture_id}.ipynb"
    gt_path = GROUND_TRUTH_DIR / f"{fixture_id}.json"
    assert nb_path.is_file(), f"Missing notebook fixture: {nb_path}"
    assert gt_path.is_file(), f"Missing ground truth file: {gt_path}"

    raw_bytes = nb_path.read_bytes()
    nb_node = nbformat.reads(raw_bytes.decode("utf-8"), as_version=4)
    nbformat.validate(nb_node)

    parsed = parse_notebook_bytes(raw_bytes)
    gt = json.loads(gt_path.read_text(encoding="utf-8"))

    assert gt["fixture_id"] == fixture_id
    assert gt["notebook_path"] == f"benchmarks/notebooks/{fixture_id}.ipynb"
    assert parsed.code_cells == gt["expected_baseline_execution"]["total_code_cells"]

    cell_ids = {c.cell_id for c in parsed.cells}
    failed_cell_id = gt["expected_baseline_execution"]["failed_cell_id"]
    if failed_cell_id is not None:
        assert failed_cell_id in cell_ids
    for iss in gt["expected_issues"]:
        if iss.get("cell_id") is not None:
            assert iss["cell_id"] in cell_ids

    for sf in gt["supporting_files"]:
        src = REPO_ROOT / sf["source_path"]
        assert src.is_file(), f"Missing supporting file: {src}"
        staged = sf["staged_relative_path"]
        assert staged == "requirements.txt" or staged.startswith("data/")


def test_fixture_specific_invariants() -> None:
    # 02_undefined_variable must retain saved outputs demonstrating hidden kernel state
    nb2 = parse_notebook_bytes((NOTEBOOKS_DIR / "02_undefined_variable.ipynb").read_bytes())
    assert any(c.saved_outputs for c in nb2.cells if c.cell_type == "code")

    # 03_wrong_order must place training cell before split cell
    nb3 = parse_notebook_bytes((NOTEBOOKS_DIR / "03_wrong_order.ipynb").read_bytes())
    idx_by_id = {c.cell_id: c.cell_index for c in nb3.cells}
    assert idx_by_id["c03_train"] < idx_by_id["c03_split"]

    # 04_hardcoded_path must contain a machine-specific path literal
    nb4_text = (NOTEBOOKS_DIR / "04_hardcoded_path.ipynb").read_text(encoding="utf-8")
    assert "C:/Users/" in nb4_text

    # 05_missing_dependency must import xgboost
    nb5_text = (NOTEBOOKS_DIR / "05_missing_dependency.ipynb").read_text(encoding="utf-8")
    assert "import xgboost" in nb5_text


# ---------------------------------------------------------------------------
# Docker image & isolation smoke tests (Phase 0 environment gate)
# ---------------------------------------------------------------------------


@pytest.mark.docker
def test_docker_sandbox_image_isolation_and_packages() -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    inspect_res = subprocess.run(
        ["docker", "image", "inspect", SANDBOX_IMAGE, "--format", "{{.Id}}"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert inspect_res.returncode == 0, f"Image {SANDBOX_IMAGE} not built: {inspect_res.stderr}"

    probe_script = """
import getpass, importlib.util, json, os, socket, sys
from importlib import metadata

assert os.geteuid() != 0, "Container must not run as root"
assert getpass.getuser() == "sandboxuser"

# Verify network is disabled
network_blocked = False
try:
    socket.create_connection(("1.1.1.1", 80), timeout=1)
except OSError:
    network_blocked = True
assert network_blocked, "Outbound network must be blocked under --network=none"

# Verify read-only rootfs blocks tampering with /opt/notebookguard/runner.py
rootfs_readonly = False
try:
    with open("/opt/notebookguard/runner.py", "a", encoding="utf-8") as fh:
        fh.write("# tamper")
except OSError:
    rootfs_readonly = True
assert rootfs_readonly, "Runner file must not be writable"

# Verify /tmp tmpfs is writable for matplotlib/ipykernel
with open("/tmp/phase0_probe.txt", "w", encoding="utf-8") as fh:
    fh.write("ok")

# Verify required CPU scientific imports, absent xgboost, and live nbclient kernel execution
import nbformat, nbclient, ipykernel, jupyter_client
import numpy, pandas, scipy, sklearn, matplotlib, matplotlib.pyplot as plt, seaborn, joblib
assert importlib.util.find_spec("xgboost") is None

fig, ax = plt.subplots()
ax.plot([0, 1], [0, 1])
plt.close(fig)

nb = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell("print('kernel_ok')")])
executed = nbclient.NotebookClient(nb, timeout=15, kernel_name="python3").execute()
kernel_output = executed.cells[0].outputs[0]["text"].strip()

dists = {d.metadata["Name"].lower().replace("_", "-"): d.version for d in metadata.distributions() if d.metadata.get("Name")}
print(json.dumps({
    "python": sys.version.split()[0],
    "uid": os.geteuid(),
    "user": getpass.getuser(),
    "network_blocked": network_blocked,
    "rootfs_readonly": rootfs_readonly,
    "kernel_output": kernel_output,
    "packages": {k: dists.get(k) for k in [
        "nbformat", "nbclient", "ipykernel", "jupyter-client",
        "numpy", "pandas", "scipy", "scikit-learn", "matplotlib", "seaborn", "joblib", "pillow"
    ]}
}))
""".strip()

    run_res = subprocess.run(
        [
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
            "--entrypoint",
            "python",
            SANDBOX_IMAGE,
            "-c",
            probe_script,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run_res.returncode == 0, f"Container probe failed:\nSTDOUT: {run_res.stdout}\nSTDERR: {run_res.stderr}"
    payload = json.loads(run_res.stdout)
    assert payload["python"].startswith("3.11.")
    assert payload["uid"] == 10001
    assert payload["network_blocked"] is True
    assert payload["rootfs_readonly"] is True
    assert payload["kernel_output"] == "kernel_ok"
    expected_pins = _load_pinned_requirements()
    assert payload["packages"] == expected_pins
