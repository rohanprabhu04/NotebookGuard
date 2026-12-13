"""Phase 2 Docker integration tests: live get_environment() against notebookguard-sandbox:dev."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings
from app.execution.environment_manager import (
    SandboxUnavailableError,
    clear_environment_cache,
    get_environment,
)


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
def test_get_environment_live_docker_image_and_fail_closed(tmp_path: Path) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    clear_environment_cache()
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        storage_root=tmp_path / "storage",
        sandbox_image="notebookguard-sandbox:dev",
    )

    env = get_environment("cpu-ml", settings=settings)
    assert env.image_id.startswith("sha256:")
    assert env.python_version.startswith("3.11.")
    assert env.network_enabled is False
    assert env.resource_hashes == {}
    assert "numpy" in env.packages
    assert "pandas" in env.packages
    assert "scikit-learn" in env.packages
    assert "xgboost" not in env.packages

    # No leaked probe containers
    ps = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            "label=notebookguard.purpose=env-probe",
            "--format",
            "{{.ID}}",
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert ps.stdout.strip() == ""

    # Missing image must fail closed
    missing_settings = Settings(
        database_url=settings.database_url,
        storage_root=settings.storage_root,
        sandbox_image="notebookguard-nonexistent:invalid",
    )
    with pytest.raises(SandboxUnavailableError):
        get_environment("cpu-ml", settings=missing_settings)

    # Unknown profile must fail closed
    with pytest.raises(ValueError):
        get_environment("gpu-ml", settings=settings)
