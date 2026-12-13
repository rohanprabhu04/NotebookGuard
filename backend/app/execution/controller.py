"""Trusted execution controller running outside the container (Owner: Member 4)."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from app.config import Settings
from app.engines.parser import NotebookParseError, parse_notebook_bytes
from app.execution.container_manager import (
    StagedResource,
    run_notebook_container,
    validate_execution_id,
    validate_staged_relative_path,
)
from app.execution.environment_manager import (
    SandboxUnavailableError,
    get_environment,
    get_profile_spec,
)
from app.execution.result_collector import (
    ExpectedCodeCell,
    _fallback_not_run_cells,
    cleanup_stale_artifact_staging,
    collect_execution_outputs,
)
from app.schemas.dtos import (
    Environment,
    Execution,
    ExecutionControllerResult,
    ExecutionRequest,
    ResourceRef,
    Version,
)
from app.services.storage_service import StorageError, StorageService, compute_sha256

_SAFE_CELL_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _extract_expected_code_cells(
    nb_bytes: bytes,
    *,
    max_notebook_bytes: int,
    max_cells: int,
) -> list[ExpectedCodeCell]:
    """Parse notebook bytes without execution and extract deterministic code cell expectations."""
    parsed = parse_notebook_bytes(
        nb_bytes,
        max_notebook_bytes=max_notebook_bytes,
        max_cells=max_cells,
    )
    raw_obj = json.loads(nb_bytes.decode("utf-8"))
    raw_cells = raw_obj.get("cells", [])

    used_ids: set[str] = set()
    explicit_flags: list[tuple[int, str | None]] = []
    for cell in parsed.cells:
        if cell.cell_type != "code":
            continue
        raw_cell = raw_cells[cell.cell_index] if cell.cell_index < len(raw_cells) else {}
        raw_cid = raw_cell.get("id") if isinstance(raw_cell, dict) else None
        if (
            isinstance(raw_cid, str)
            and _SAFE_CELL_ID_RE.match(raw_cid)
            and raw_cid not in used_ids
        ):
            used_ids.add(raw_cid)
            explicit_flags.append((cell.cell_index, raw_cid))
        else:
            explicit_flags.append((cell.cell_index, None))

    expected: list[ExpectedCodeCell] = []
    for idx, explicit_cid in explicit_flags:
        if explicit_cid is not None:
            expected.append(
                ExpectedCodeCell(cell_index=idx, cell_id=explicit_cid, has_explicit_id=True)
            )
            continue

        candidate = f"cell-{idx}"
        suffix = 1
        while candidate in used_ids:
            candidate = f"cell-{idx}-{suffix}"
            suffix += 1
        used_ids.add(candidate)
        expected.append(
            ExpectedCodeCell(cell_index=idx, cell_id=candidate, has_explicit_id=False)
        )

    return expected


def _blocked_result(
    *,
    execution_id: str,
    version_id: str,
    expected_cells: list[ExpectedCodeCell],
    reason: str,
    environment: Environment | None = None,
) -> ExecutionControllerResult:
    return ExecutionControllerResult(
        execution=Execution(
            execution_id=execution_id,
            version_id=version_id,
            status="blocked",
            duration_ms=0,
            total_code_cells=len(expected_cells),
            completed_code_cells=0,
            failed_cell_id=None,
            error=reason,
            cells=_fallback_not_run_cells(expected_cells),
            environment=environment,
        ),
        executed_notebook_artifact_path=None,
        logs_artifact_path=None,
    )


def execute_version(
    version: Version,
    files: list[ResourceRef],
    profile: str = "cpu-ml",
    execution_id: str | None = None,
    *,
    settings: Settings | None = None,
    storage: StorageService | None = None,
    docker_client: Any = None,
    staging_root: Path | None = None,
) -> ExecutionControllerResult:
    """Execute a validated notebook version in an isolated disposable container."""
    exec_id = execution_id or str(uuid.uuid4())
    cfg = settings or Settings.from_env()
    store = storage or StorageService(cfg.storage_root)

    cleanup_stale_artifact_staging(staging_root=staging_root)

    # 0. Validate execution_id before staging or container creation.
    try:
        exec_id = validate_execution_id(exec_id)
    except ValueError as exc:
        return _blocked_result(
            execution_id=exec_id,
            version_id=version.version_id,
            expected_cells=[],
            reason=str(exc),
        )

    # 1. Fail closed immediately on unknown profile / invalid policy settings.
    try:
        spec = get_profile_spec(profile, settings=cfg)
    except ValueError as exc:
        return _blocked_result(
            execution_id=exec_id,
            version_id=version.version_id,
            expected_cells=[],
            reason=str(exc),
        )

    # 2. Load and SHA-256 verify notebook version bytes before touching Docker.
    nb_key = store.version_notebook_key(version.notebook_id, version.version_id)
    try:
        nb_bytes = store.read_bytes(nb_key)
    except (FileNotFoundError, StorageError, OSError) as exc:
        return _blocked_result(
            execution_id=exec_id,
            version_id=version.version_id,
            expected_cells=[],
            reason=f"Notebook artifact unavailable for execution: {exc}",
        )

    actual_nb_sha = compute_sha256(nb_bytes)
    if actual_nb_sha != version.sha256:
        return _blocked_result(
            execution_id=exec_id,
            version_id=version.version_id,
            expected_cells=[],
            reason=(
                f"Notebook SHA-256 mismatch for version '{version.version_id}': "
                f"expected {version.sha256}, got {actual_nb_sha}."
            ),
        )

    # 3. Parse notebook structure without executing code.
    try:
        expected_cells = _extract_expected_code_cells(
            nb_bytes,
            max_notebook_bytes=cfg.max_notebook_mb * 1024 * 1024,
            max_cells=cfg.max_cells,
        )
    except NotebookParseError as exc:
        return _blocked_result(
            execution_id=exec_id,
            version_id=version.version_id,
            expected_cells=[],
            reason=f"Invalid notebook structure ({exc.code}): {exc.message}",
        )

    # 4. Inspect target Docker sandbox image (never fall back to host execution).
    try:
        env = get_environment(profile, settings=cfg, docker_client=docker_client)
    except (SandboxUnavailableError, ValueError) as exc:
        reason = exc.message if isinstance(exc, SandboxUnavailableError) else str(exc)
        return _blocked_result(
            execution_id=exec_id,
            version_id=version.version_id,
            expected_cells=expected_cells,
            reason=reason,
        )

    # 5. Resolve, path-validate, and SHA-256 verify every supporting ResourceRef.
    staged_resources: list[StagedResource] = []
    resource_hashes: dict[str, str] = {}
    for ref in files:
        try:
            rel_path = validate_staged_relative_path(ref.relative_path)
            if rel_path in resource_hashes:
                raise ValueError(f"Duplicate resource relative_path: {rel_path!r}")
            host_path = store.resolve_key(ref.storage_key)
        except (ValueError, StorageError) as exc:
            return _blocked_result(
                execution_id=exec_id,
                version_id=version.version_id,
                expected_cells=expected_cells,
                reason=f"Invalid resource reference '{ref.relative_path}': {exc}",
                environment=env,
            )

        if host_path.is_symlink() or not host_path.is_file():
            return _blocked_result(
                execution_id=exec_id,
                version_id=version.version_id,
                expected_cells=expected_cells,
                reason=f"Supporting resource '{rel_path}' is missing or is a symlink.",
                environment=env,
            )

        try:
            res_bytes = host_path.read_bytes()
        except OSError as exc:
            return _blocked_result(
                execution_id=exec_id,
                version_id=version.version_id,
                expected_cells=expected_cells,
                reason=f"Unable to read supporting resource '{rel_path}': {exc}",
                environment=env,
            )

        actual_res_sha = compute_sha256(res_bytes)
        if actual_res_sha != ref.sha256:
            return _blocked_result(
                execution_id=exec_id,
                version_id=version.version_id,
                expected_cells=expected_cells,
                reason=(
                    f"Supporting resource SHA-256 mismatch for '{rel_path}': "
                    f"expected {ref.sha256}, got {actual_res_sha}."
                ),
                environment=env,
            )

        staged_resources.append(StagedResource(relative_path=rel_path, source_path=host_path))
        resource_hashes[rel_path] = ref.sha256

    run_env = env.model_copy(update={"resource_hashes": resource_hashes})

    # 6. Validate internal ExecutionRequest contract before launching container.
    exec_req = ExecutionRequest(
        execution_id=exec_id,
        version_id=version.version_id,
        notebook_storage_key=nb_key,
        resources=files,
        profile=spec.name,
        image_id=run_env.image_id,
        cell_timeout_seconds=spec.cell_timeout_seconds,
        run_timeout_seconds=spec.run_timeout_seconds,
        memory=spec.memory,
        cpus=spec.cpus,
        pids=spec.pids,
    )

    try:
        _, collected = run_notebook_container(
            execution_id=exec_req.execution_id,
            image_id=exec_req.image_id,
            notebook_bytes=nb_bytes,
            resources=staged_resources,
            spec=spec,
            docker_client=docker_client,
            on_outputs=lambda outcome, out_dir: collect_execution_outputs(
                outcome=outcome,
                out_dir=out_dir,
                version_id=exec_req.version_id,
                expected_cells=expected_cells,
                environment=run_env,
                run_timeout_seconds=exec_req.run_timeout_seconds,
                staging_root=staging_root,
            ),
        )
    except SandboxUnavailableError as exc:
        return _blocked_result(
            execution_id=exec_id,
            version_id=version.version_id,
            expected_cells=expected_cells,
            reason=exc.message,
            environment=run_env,
        )

    assert collected is not None
    return collected
