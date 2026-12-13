# NotebookGuard — Member 4 Implementation Plan (Sandbox & Verification)

> **Owner:** Member 4  
> **Normative References:** [.agents/plans/TEAM_PLAN.md](.agents/plans/TEAM_PLAN.md) · [.agents/spec/SANDBOX_VERIFICATION.md](.agents/spec/SANDBOX_VERIFICATION.md) · [.agents/spec/BACKEND.md](.agents/spec/BACKEND.md) · [.agents/spec/PROJECT_DETAILS.md](.agents/spec/PROJECT_DETAILS.md)

---

## 1. Current State & Ownership Boundaries

Core Backend (Member 2), AI Engine (Member 3), and Frontend (Member 1) already have implementations in place, while Member 4's directories are currently scaffolds/stubs:

- **Owned Paths:**
  - `sandbox/Dockerfile`, `sandbox/requirements.txt`, `sandbox/runner.py`, `sandbox/tests/`
  - `backend/app/execution/` (`__init__.py`, `environment_manager.py`, `container_manager.py`, `result_collector.py`, `controller.py`)
  - `backend/app/verification/` (`__init__.py`, `verifier.py`, `comparator.py`)
  - `benchmarks/evaluation.py`, `benchmarks/notebooks/`, `benchmarks/ground_truth/`
- **Golden Rules:**
  - Never read/write SQLite directly or call Agnes. Return `Environment`, `ExecutionControllerResult`, and `Verification` DTOs from `backend/app/schemas/dtos.py`.
  - Never fall back to host execution if Docker is unavailable.
  - Do not edit Member 1/2/3 files without coordinating.

---

## 2. Critical Integration Findings from Existing Backend Code

Inspecting `backend/app/services/orchestrator.py`, `backend/app/database/repository.py`, `backend/app/database/models.py`, `backend/app/engines/parser.py`, `backend/app/services/notebook_service.py`, and `backend/app/engines/report_builder.py` reveals five key integration constraints:

1. **Exact Call Signatures (`backend/app/services/orchestrator.py`):**
   - `get_environment(profile: str = "cpu-ml") -> Environment`
     - `Orchestrator.check_health()` treats any raised exception as `sandbox_available: false`. `get_environment` **must raise** on unknown profile, Docker daemon down, or missing image.
   - `execute_version(version: Version, files: list[ResourceRef], profile: str = "cpu-ml", execution_id: str | None = None) -> ExecutionControllerResult`
     - `Orchestrator` does **not** pass `settings` or `storage`. Resolve `Settings.from_env()` (from `backend/app/config.py`) and construct `StorageService(settings.storage_root)` internally (while also accepting optional `settings: Settings | None = None` and `storage: StorageService | None = None` kwargs for isolated unit tests).
   - `verify(execution: Execution, baseline: Execution | None, issues: list[Issue], repairs: list[Repair], analysis_id: str | None = None) -> Verification`

2. **Artifact Lifecycle vs. `finally` Cleanup (`Orchestrator._run_execution_and_persist`):**
   - `orchestrator.py` copies `ctrl_res.executed_notebook_artifact_path` (max 20 MB) and `ctrl_res.logs_artifact_path` (max 5 MB) via `storage.copy_from_external_atomic(...)` **after** `execute_version(...)` returns.
   - If `finally:` deletes the entire temp run directory including those two paths, `orchestrator.py` will hit `FileNotFoundError` and drop `output_storage_key` / `logs_storage_key`.
   - **Solution:** Inside `finally:`, always kill/remove the container and delete the container's mounted input/work directories, while placing only the 2 validated, sanitized regular files (`executed.ipynb`, `logs.json`) into a small host-side artifact staging directory (and sweep stale staging dirs older than a short TTL on controller startup/runs).

3. **Notebook Path & `cell_id` Alignment for `nbformat <= 4.4` Uploads:**
   - `notebook_service.py` writes raw uploaded bytes to `StorageService.version_notebook_key(notebook_id, version_id)`.
   - If the uploaded `.ipynb` lacks `"id"` fields on cells, `parser.py` generates UUIDs in `cells_json` in SQLite, while the raw file on disk still lacks `"id"`s (repaired versions written by `repair_engine.py` *do* contain `c["id"]`).
   - **Solution:** In `sandbox/runner.py`, track cells by **both** `cell_index` (0-based across all cells) and `cell.get("id")`. Coordinate with Member 2 at Gate 1 on whether `orchestrator.py` should optionally pass `cells` or inject canonical IDs into the staged notebook copy; otherwise `controller.py` uses `cell.get("id")` when valid/unique and falls back deterministically while respecting `UNIQUE(execution_id, cell_id)`.

4. **SQLite CHECK Constraints (`backend/app/database/models.py`):**
   - `0 <= completed_code_cells <= total_code_cells` (never count a failed cell as completed).
   - `duration_ms` must be `None` or `>= 0`.
   - `(execution_id, cell_id)` must be unique in `Execution.cells`.
   - Every code cell must appear with status `'passed'`, `'failed'`, or `'not_run'`.

5. **How `report_builder.py` Consumes `Verification.checks`:**
   - `_derive_issue_status_for_report` marks an `Issue` as `"resolved"` in the report **only** when `Verification.checks` has at least one check with `check.issue_id == issue.issue_id` and all checks for that `issue_id` have `status == "passed"`.
   - `logs.json` returned via `logs_artifact_path` is bundled into the export ZIP as `logs/execution_logs.json` by `build_report_package_zip`.

---

## 3. Step-by-Step Implementation Plan

### Phase 0 — Environment Gate & Pinned Sandbox Image (`sandbox/`)
**Goal:** Build and verify the isolated Docker image before implementing controller code.

1. **Pin packages in `sandbox/requirements.txt`:**
   - Verify Python 3.11 compatibility and pin exact versions for: `nbformat`, `nbclient`, `ipykernel`, `jupyter_client`, `numpy`, `pandas`, `scipy`, `scikit-learn`, `matplotlib`, `seaborn`, `joblib`.
2. **Harden `sandbox/Dockerfile`:**
   - Keep `FROM python:3.11-slim`, install `requirements.txt` with `--no-cache-dir`, create non-root `sandboxuser`, copy `runner.py` to `/opt/notebookguard/runner.py` (owned by root, readable/executable by `sandboxuser`).
   - Configure non-interactive / read-only-friendly environment defaults (`MPLBACKEND=Agg`, `IPYTHONDIR=/tmp/ipython`, `MPLCONFIGDIR=/tmp/matplotlib`, `HOME=/tmp/sandboxhome`) so `--read-only` rootfs + `--tmpfs /tmp` works cleanly.
   - Build and tag `notebookguard-sandbox:dev` (`SANDBOX_IMAGE` in `backend/app/config.py`).
3. **Create the 5 Phase-0 baseline benchmark fixtures** in `benchmarks/notebooks/` and `benchmarks/ground_truth/`:
   - `01_working` (clean control + small synthetic CSV)
   - `02_undefined_variable` (hidden kernel state / `NameError`)
   - `03_wrong_order` (training cell placed before `train_test_split` cell)
   - `04_hardcoded_path` (`pd.read_csv("C:/Users/Alice/data.csv")` with supplied `data.csv`)
   - `05_missing_dependency` (`import xgboost` absent from pinned image)

---

### Phase 1 — In-Container Notebook Runner (`sandbox/runner.py`)
**Goal:** Standalone disposable executor that runs inside the container, executes code cells top-to-bottom, and emits structured JSON + executed `.ipynb`.

1. **Fixed CLI & Path Contract (no arbitrary args):**
   - Fixed invocation: `python /opt/notebookguard/runner.py --input /work/input.ipynb --output-notebook /work/out/executed.ipynb --output-result /work/out/result.json --cell-timeout <N>`
   - Working directory inside container: `/workspace` (where read-only staged inputs live at `/workspace/data/<basename>` and `/workspace/requirements.txt`) so relative paths like `pd.read_csv("data/data.csv")` resolve consistently.
2. **Execution Behavior (`nbformat` + `nbclient`):**
   - Read `/work/input.ipynb` with `nbformat.read(..., as_version=4)`.
   - Clear pre-existing saved outputs and `execution_count` on code cells in the working copy before execution so historical outputs cannot pass as fresh outputs.
   - Start a fresh `python3` kernel via `nbclient.NotebookClient(nb, timeout=cell_timeout, kernel_name="python3", allow_errors=False, resources={"metadata": {"path": "/workspace"}})`.
   - **Per-cell instrumentation:** Execute code cells in displayed order via `client.execute_cell(cell, cell_index)` inside `with client.setup_kernel():`, measuring `duration_ms` with `time.monotonic()`.
   - On `CellExecutionError` or `CellTimeoutError`: record `status="failed"` + bounded error (`ename: evalue` + truncated traceback), save the partial `executed.ipynb`, mark all remaining code cells `status="not_run"`, and stop.
   - Do not execute `markdown` or `raw` cells.
3. **Output & Log Bounding:**
   - Capture per-cell `cell_index`, `cell_id` (`cell.get("id")`), `status` (`passed`/`failed`/`not_run`), `duration_ms`, `error` (bounded, e.g. 2000 chars), and `output_excerpt` (safe plain-text stream / `text/plain` summary bounded, e.g. 500–1000 chars; ignore HTML/JS/SVG).
   - Write `executed.ipynb` and `result.json` atomically to `/work/out/`.
   - Exit `0` when `result.json` is written (notebook code failures are represented in JSON; reserve non-zero exit for runner/kernel startup failures).

---

### Phase 2 — Environment Inventory (`backend/app/execution/environment_manager.py`)
**Goal:** Implement `get_environment(profile: str = "cpu-ml") -> Environment`.

1. **Profile Validation (Fail Closed):**
   - Maintain a profile registry (initially `"cpu-ml"` mapped to `settings.sandbox_image`, `settings.sandbox_memory`, `settings.sandbox_cpus`, `settings.sandbox_pids`, `settings.cell_timeout_seconds`, `settings.run_timeout_seconds`).
   - Raise `ValueError` / `SandboxUnavailableError` for any unknown profile.
2. **Docker Image Inspection (Never Inspect Flask's Python):**
   - Connect via `docker.from_env()`, verify daemon ping, inspect target image (`client.images.get(image_name)`).
   - Capture immutable `image_id` (image `.id` / digest).
   - Run an ephemeral read-only probe container (`network_mode="none"`, non-root, `--rm`, short timeout) with a fixed command inspecting `sys.version`, `platform.platform()`, and `importlib.metadata.distributions()` to populate `packages` (`{name.lower(): version}`).
   - Cache the inventory keyed by `(profile, image_id)` in memory (invalidated if `image_id` changes) so `GET /health` and repeated analyses remain fast.
   - Return `Environment(image_id=..., python_version=..., platform=..., packages=..., network_enabled=False, resource_hashes={})`.

---

### Phase 3 — Container Lifecycle & Isolation (`backend/app/execution/container_manager.py`)
**Goal:** Enforce mandatory isolation controls, independent wall-clock timeout, and guaranteed cleanup.

1. **Staged Workspace Layout (per `execution_id`):**
   - Create isolated host temp directories:
     - `inputs_dir`: staged `data/<sanitized_basename>` and `requirements.txt`, mounted **read-only** (`:ro`) at `/workspace` so notebook code cannot mutate staged datasets while relative paths resolve from `cwd="/workspace"`.
     - `work_dir`: contains `input.ipynb` and writable `out/` mounted at `/work`.
2. **Container Security Flags (Docker SDK `containers.create` / `start`):**
   - `network_mode="none"`
   - `user="sandboxuser"`
   - `cap_drop=["ALL"]`
   - `security_opt=["no-new-privileges:true"]`
   - `read_only=True` with `tmpfs={"/tmp": "rw,nosuid,nodev,size=256m"}` (verify `noexec` compatibility with `ipykernel` / scientific `.so` loading on local Docker before enabling `noexec`)
   - `mem_limit=settings.sandbox_memory` (`"2g"`), `memswap_limit=settings.sandbox_memory`
   - `nano_cpus=int(settings.sandbox_cpus * 1e9)`
   - `pids_limit=settings.sandbox_pids` (`128`)
   - Minimal sanitized `environment` (`HOME`, `MPLBACKEND`, `MPLCONFIGDIR`, `IPYTHONDIR`, `PYTHONDONTWRITEBYTECODE`) — **zero** backend env vars or API keys.
   - `labels={"notebookguard.managed": "true", "notebookguard.execution_id": execution_id}`
   - Never use `shell=True` or interpolate notebook text into command arguments.
3. **Independent Wall-Clock Timeout & Cleanup:**
   - Enforce `run_timeout_seconds` on the host controller independently of `runner.py`.
   - On timeout: `container.kill()`, record `timed_out=True`.
   - Capture bounded container stdout/stderr (`logs(tail=...)`, capped bytes) for diagnostics if `result.json` is missing.
   - In `finally:`: always `container.remove(force=True)` and delete `inputs_dir` and `work_dir`.
   - Implement `sweep_orphan_containers()` filtering strictly by `label="notebookguard.managed=true"` (never remove unrelated containers).

---

### Phase 4 — Untrusted Result Collector & Controller (`result_collector.py` & `controller.py`)
**Goal:** Validate untrusted container outputs and return `ExecutionControllerResult`.

1. **Untrusted Output Validation (`backend/app/execution/result_collector.py`):**
   - Verify output files are regular files (`not path.is_symlink()`), contained inside `work_dir/out`, and within size limits (`executed.ipynb <= 20 MB`, `result.json <= 5 MB`).
   - Parse `result.json` with a strict Pydantic schema (`extra="forbid"`).
   - **Cross-check against host-known notebook structure:**
     - Verify expected code cell count and cell IDs/indices match the input notebook.
     - Reconcile container exit code / host timeout / OOM (`ExitCode == 137` or `State.OOMKilled`) with runner output:
       - Host wall timeout -> force `Execution.status = "timeout"`, mark remaining cells `not_run`.
       - Container OOM -> `Execution.status = "failed"` with memory-limit error (never `"passed"`).
       - Enforce `0 <= completed_code_cells <= total_code_cells` and unique `cell_id`s.
   - Sanitize `error` and `output_excerpt` strings, validate `executed.ipynb` via `nbformat.reads(..., as_version=4)` (stripping unsafe MIME types such as `text/html`, `image/svg+xml`, `application/javascript`), and write sanitized `logs.json` + validated `executed.ipynb` to host artifact staging files.

2. **Execution Controller (`backend/app/execution/controller.py`):**
   - Implement `execute_version(version, files, profile="cpu-ml", execution_id=None, *, settings=None, storage=None) -> ExecutionControllerResult`:
     1. Validate `profile`; get `Environment` via `get_environment(profile)` (if unavailable, return `blocked` result or raise `SandboxUnavailableError`).
     2. Resolve notebook bytes via `StorageService.version_notebook_key(version.notebook_id, version.version_id)` and verify SHA-256 against `version.sha256` (fail closed as `blocked` on mismatch/missing).
     3. Parse notebook structure without executing code to obtain expected code cells and IDs.
     4. Resolve and hash-verify every `ResourceRef` in `files` (`storage.resolve_key(ref.storage_key)`, verify `compute_sha256` == `ref.sha256`, validate `ref.relative_path` is `requirements.txt` or `data/<basename>` with no traversal/symlinks). Populate `resource_hashes = {ref.relative_path: ref.sha256}`.
     5. Build `ExecutionRequest`, run `container_manager`, validate via `result_collector`, attach `Environment` with `resource_hashes`, and return `ExecutionControllerResult`.

---

### Phase 5 — Independent Verifier & Comparator (`backend/app/verification/`)
**Goal:** Implement `verify(execution, baseline, issues, repairs, analysis_id=None) -> Verification` and optional numerical comparison.

1. **Verification Checks (`backend/app/verification/verifier.py`):**
   - **Top-level statuses:**
     - `execution_reproducibility`: `"passed"` iff `execution.status == "passed"`, `execution.completed_code_cells == execution.total_code_cells`, and `execution.environment is not None`; `"failed"` for `"failed"` / `"timeout"`; `"not_tested"` for `"blocked"` / `"error"` / `"queued"` / `"running"`.
     - `scientific_result_reproducibility`: default `"not_tested"` unless explicit numerical comparison evidence is supplied via `comparator.py`.
   - **Check 1 — Clean execution (`issue_id=None`):** records `completed_code_cells / total_code_cells`, `duration_ms`, and `image_id`.
   - **Check 2 — Environment & input parity vs. `baseline` (`issue_id=None`, when `baseline` is present):** compare `image_id`, `python_version`, and `resource_hashes`; surface any differences in check evidence.
   - **Per-Issue Checks (`check.issue_id = issue.issue_id`):**
     - Only emit checks for issues with concrete runtime/repair relevance (e.g., linked to an applied repair on `execution.version_id` or matching `issue.cell_id` / category):
       - **Previously failing cell:** Verify `issue.cell_id` (or baseline's `failed_cell_id`) was reached and has `status == "passed"`. If `status == "not_run"` -> `"not_tested"` (never `"passed"`).
       - **Hardcoded path / Missing resource:** Confirm `issue.cell_id` passed **and** referenced resource is present in `execution.environment.resource_hashes` when applicable.
       - **Missing dependency:** Confirm affected cell passed and/or package exists in `execution.environment.packages`.
       - **Undefined variable / Execution order:** Confirm affected cell was reached and passed in top-to-bottom fresh kernel order.
       - **Randomness / External resource / Unsupported syntax:** Do not mark scientific equivalence or external network calls resolved without explicit proof; keep `"not_tested"` where appropriate.

2. **Optional Comparator (`backend/app/verification/comparator.py`):**
   - Pure helper `compare_numerical_results(baseline_metrics, target_metrics, *, rel_tol=1e-6, abs_tol=1e-9)` using `math.isclose` (and optional NumPy `allclose`), returning explicit `Check` + `"passed" | "failed" | "not_tested"` only when documented reference metrics and tolerances exist.

---

### Phase 6 — Security Tests, Integration Tests & Benchmarks
**Goal:** Verify isolation, fail-closed guarantees, Gate 1 end-to-end flow, and benchmark metrics.

1. **Unit & Security Test Suite (`sandbox/tests/` + `backend/tests/unit/`):**
   - **No-Docker unit tests:**
     - `verifier.py`: `passed`, `failed`, `timeout`, `blocked`, `error`, partial execution (`not_run` cell after earlier failure), environment mismatch vs. baseline, missing resource stays unresolved, `scientific_result_reproducibility == "not_tested"` default.
     - `result_collector.py`: symlink rejection, path traversal rejection, oversize file rejection, malformed JSON, OOM/timeout reconciliation, cell count mismatch rejection.
   - **Real Docker integration & security tests (`@pytest.mark.docker`):**
     - `01_working` passes cleanly (`network_enabled=False`, `environment` populated).
     - `02_undefined_variable` fails with `NameError` despite saved outputs in input `.ipynb`.
     - `03_wrong_order` fails top-to-bottom.
     - `04_hardcoded_path` fails on baseline -> passes after repair with staged `data/data.csv`.
     - `05_missing_dependency` fails with `ModuleNotFoundError`.
     - **Network blocked:** `urllib.request.urlopen` / `socket.create_connection` fails inside container.
     - **Credential & filesystem isolation:** `os.environ` inside container contains no `AGNES_API_KEY` or `DATABASE_URL`; `/workspace/data/...` is read-only.
     - **Timeout & orphan cleanup:** infinite loop triggers timeout kill; `docker ps -a --filter label=notebookguard.managed=true` is empty afterward.
     - **Unavailable Docker:** returns `blocked` status and never runs code on host.

2. **Joint Gate 1 End-to-End Integration with Member 2:**
   - Run real Flask API + `backend/worker.py` with real `execute_version` and `verify` on `04_hardcoded_path.ipynb` + `data.csv` from upload -> analyze (`run_baseline=true`) -> apply repair -> execute -> verification -> HTML/ZIP report download.

3. **Benchmark Harness (`benchmarks/evaluation.py`):**
   - Expand from the 5 initial fixtures toward 30–50 realistic + injected notebooks with `ground_truth/*.json`.
   - Compare: (1) manual workflow, (2) deterministic static checks + sandbox execution without AI, and (3) full NotebookGuard under identical environment and timeout budgets.
   - Record TP, FP, FN, precision, recall, accepted/proposed repairs, verified/accepted repairs, successful/attempted runs, blocked/skipped counts with explicit denominators, and elapsed time.

---

## 4. Recommended Build Sequence

1. **Step 1:** Pin `sandbox/requirements.txt`, harden `sandbox/Dockerfile`, build `notebookguard-sandbox:dev`, and smoke-test non-root + `--network=none`.
2. **Step 2:** Implement `sandbox/runner.py` and verify directly inside `docker run` with `01_working.ipynb` and `04_hardcoded_path.ipynb`.
3. **Step 3:** Implement `environment_manager.py`, `container_manager.py`, `result_collector.py`, and `controller.py`; verify `GET /api/v1/health` reports `sandbox_available: true`.
4. **Step 4:** Implement `verifier.py` + `comparator.py` and unit-test all verification edge cases.
5. **Step 5:** Complete **Gate 1** integration with Member 2 (including `cell_id` alignment for `nbformat <= 4.4` uploads).
6. **Step 6:** Run the full security test suite (`sandbox/tests/`) and populate `benchmarks/` + `benchmarks/evaluation.py`.
