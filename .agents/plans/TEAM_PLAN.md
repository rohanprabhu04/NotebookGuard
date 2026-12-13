# NotebookGuard — Unified Team & Parallel Integration Plan

> **Purpose:** Single operational playbook so all 4 members can build **Frontend**, **Core Backend**, **AI Engine**, and **Sandbox & Verification** independently in parallel, then integrate cleanly with zero contract drift or merge conflicts.
>
> **Normative References:** [PROJECT_DETAILS.md](../spec/PROJECT_DETAILS.md) · [BACKEND.md](../spec/BACKEND.md) · [AI_ENGINE.md](../spec/AI_ENGINE.md) · [FRONTEND.md](../spec/FRONTEND.md) · [SANDBOX_VERIFICATION.md](../spec/SANDBOX_VERIFICATION.md)

---

## 1. Folder Ownership & Conflict-Free Boundaries

Each component lives in isolated directories. **Do not edit another member's files without coordinating.**

| Member | Component | Owned Paths | Shared Contracts Consumed / Owned |
|---|---|---|---|
| **Member 1** | **Frontend** | `frontend/` (`src/{api,types,components,pages,hooks,mocks,utils}`, `tests/`, `.env.example`) | Consumes `BACKEND.md` REST API & `frontend/src/types/api.ts` |
| **Member 2** | **Core Backend & DB** *(Integration Owner)* | `backend/app/{routes,schemas,services,engines,database,workers,templates}/`, `backend/run.py`, `backend/worker.py`, `backend/requirements.txt`, `backend/.env.example`, `backend/tests/{unit,integration}/` | **Owns** `BACKEND.md` DTOs (`backend/app/schemas/dtos.py`) & REST API |
| **Member 3** | **AI Engine (Agnes)** | `backend/app/ai_engine/` (`client.py`, `context_builder.py`, `prompts.py`, `validator.py`, `service.py`), `backend/tests/ai/` | **Owns** `AI_ENGINE.md` interface (`analyze`, `analyze_failure`, `summarize`) |
| **Member 4** | **Sandbox & Verification** | `backend/app/execution/`, `backend/app/verification/`, `sandbox/`, `benchmarks/` | **Owns** `SANDBOX_VERIFICATION.md` interface (`get_environment`, `execute_version`, `verify`) |

### Golden Rule of Boundaries
- **Only Member 2's Core Backend** reads/writes SQLite, manages `storage/`, assigns UUIDs, and creates `Version` rows.
- **Member 1 (Frontend)** never talks to Agnes, SQLite, or Docker directly.
- **Member 3 (AI Engine)** never writes to SQLite, modifies `.ipynb` files, or touches Docker. It only returns `AIResult` (validated `AIProposal`s).
- **Member 4 (Sandbox/Verification)** never writes to SQLite or calls Agnes. It returns `ExecutionControllerResult` and `Verification` DTOs to Core Backend.

---

## 2. Phase 0 — Contract Freeze & Environment Gate (Days 1–2)

**All 4 members complete Gate 0 before splitting into parallel tracks:**

1. **Contract Freeze:**
   - Review `backend/app/schemas/dtos.py` and `frontend/src/types/api.ts`.
   - Confirm REST envelope `{ "success": bool, "data": ..., "error": { "code", "message" } | null }` and all `/api/v1` paths from [BACKEND.md](../spec/BACKEND.md).
   - Confirm internal Python signatures:
     - AI (`AI_ENGINE.md`): `analyze(context: AIContext) -> AIResult`, `analyze_failure(context: AIContext) -> AIResult`, `summarize(report_facts: dict) -> str`
     - Sandbox (`SANDBOX_VERIFICATION.md`): `get_environment(profile: str) -> Environment`, `execute_version(version: Version, files: list[ResourceRef], profile: str, execution_id: str | None) -> ExecutionControllerResult`, `verify(execution: Execution, baseline: Execution | None, issues: list[Issue], repairs: list[Repair], analysis_id: str | None) -> Verification`
   - **Rule:** Any breaking contract change requires a dedicated PR approved by all 4 members that updates the `.md` spec + `dtos.py` + `api.ts` + frontend mocks simultaneously.
2. **Environment Verification (Parallel):**
   - **Member 1:** Initialize Vite + React + TypeScript + Tailwind in `frontend/`, set `VITE_API_BASE_URL=http://localhost:5000/api/v1` in `frontend/.env`.
   - **Member 2:** Create Python 3.11 venv, install `backend/requirements.txt`, verify SQLite WAL + `foreign_keys=ON`.
   - **Member 3:** Register Agnes account (`platform.agnes-ai.com`), verify actual endpoint/model ID/auth/response format with a minimal text request, save key privately in `backend/.env`, commit a sanitized response fixture (no secrets).
   - **Member 4:** Verify Docker Engine/Desktop locally, build `sandbox/Dockerfile` (`notebookguard-sandbox:dev`), verify network isolation (`--network=none`), non-root user, and memory/CPU/PID limits.
3. **5 Baseline Fixtures (Shared in `benchmarks/notebooks/` + `benchmarks/ground_truth/`):**
   - `01_working` (clean control)
   - `02_undefined_variable` (hidden kernel state)
   - `03_wrong_order` (training before split)
   - `04_hardcoded_path` (e.g. `C:/Users/.../data.csv` with supplied dataset)
   - `05_missing_dependency` (e.g. `import xgboost` absent from pinned image)

---

## 3. Parallel Execution Tracks (Days 3–8)

Once Gate 0 is signed off, all 4 tracks run **simultaneously with zero cross-blocking** using the frozen DTOs and local stubs/mocks:

### Track A — Member 1 (Frontend)
- **Develop against:** `frontend/src/mocks/fixtures.ts` (strictly matching `BACKEND.md` DTOs; clearly labeled `MOCK MODE` and toggled via env/flag).
- **Build order:**
  1. Shared HTTP client (`src/api/client.ts`) with envelope unwrapping, `AbortController`, timeout, and error mapping (`400`, `404`, `409`, `413`, `503`, `500`).
  2. Landing & Upload views (explicit checkboxes for `run_baseline` and `allow_ai`, both defaulting `false`).
  3. Workspace & Analysis views (cell viewer with 1-based display for 0-based `cell_index`, historical saved outputs badge, 1–2s job polling with backoff, AI status warnings).
  4. Issue Inspector & Repair Review (side-by-side Monaco diff for `replace_cell`, before/after preview for `move_cell`, accept/reject/edit preserving `expected_source_sha256`, apply repairs).
  5. Execution, Verification, Report & History views + `.ipynb` / `.html` / `.zip` Blob downloads.

### Track B — Member 2 (Core Backend & Persistence)
- **Develop against:** Local stub functions for `ai_engine.analyze` and `execution.execute_version` / `verification.verify` returning valid Pydantic DTOs from `dtos.py`.
- **Build order:**
  1. SQLAlchemy 2 ORM (`database/models.py`, `db.py`) + typed repository (`database/repository.py`) + path-contained `storage_service.py`.
  2. Notebook upload validation + `engines/parser.py` (`nbformat` v4, stable `cell_id`, original SHA-256 preserved).
  3. `engines/static_analyzer.py` (AST def/use order, Ruff `F821`, hardcoded paths, unseeded randomness, dependency check vs `Environment`, magic handling).
  4. `engines/repair_engine.py` (UTF-8 source SHA-256 check, conflict detection, atomic new `Version` creation, clear outputs/counts).
  5. REST routes (`routes/`) + local single-process `workers/job_worker.py` (atomic job claim, startup stale-job recovery, stage updates, short DB transactions) + `engines/report_builder.py`.

### Track C — Member 3 (AI Engine)
- **Develop against:** `AIContext` JSON fixtures (derived from the 5 benchmark notebooks + static findings) and mocked Agnes HTTP responses (`pytest`).
- **Build order:**
  1. `ai_engine/client.py`: Verified Agnes HTTP protocol, 30s timeout, max 2 retries for `429`/`5xx`/timeout with `Retry-After` + jitter, no retry on `400`/`401`/`403`, sanitized logging.
  2. `ai_engine/context_builder.py`: Minimized cell/finding/traceback extraction, secret detection/redaction (skip transfer + warn if unsafe), prompt-injection framing (untrusted data), token-budget truncation.
  3. `ai_engine/prompts.py`: System prompt + JSON proposal schema; handle `allow_ai=False` -> `status="skipped"`.
  4. `ai_engine/validator.py`: Strict Pydantic validation, reject hallucinated `cell_id`s / unknown ops / duplicate edits, compute `expected_source_sha256` in Python (never trust model hashes), bounded 1 formatting retry, `invalid_response` fallback.
  5. Unit test suite (`backend/tests/ai/`) covering: valid proposal, missing resource (empty ops), invalid JSON, hallucinated cell, unsupported op, prompt injection, `401`, `429`, timeout, consent denied.

### Track D — Member 4 (Sandbox & Verification)
- **Develop against:** Standalone CLI/pytest harness passing `ExecutionRequest` & fixture notebooks directly into `sandbox/` and `execution/`.
- **Build order:**
  1. `sandbox/Dockerfile` + `sandbox/requirements.txt` + `sandbox/runner.py` (`nbclient` `allow_errors=False`, per-cell timing/status/excerpt, partial notebook capture on failure).
  2. `execution/environment_manager.py`: Inspect target Docker image (`image_id`, Python version, platform, installed packages) — never Flask's interpreter.
  3. `execution/container_manager.py` & `controller.py`: Read-only staged inputs (`data/<basename>`, `requirements.txt` at root), bounded writable `/workspace`, `--network=none`, non-root, dropped caps, `no-new-privileges`, memory/CPU/PID limits, wall timeout kill, guaranteed `finally` cleanup + orphan container sweep.
  4. `execution/result_collector.py`: Treat runner output as untrusted; validate schema, cell IDs, counts, file types, sizes, path containment.
  5. `verification/verifier.py` & `comparator.py`: Clean execution, previously-failing cell, missing resource, dependency, and optional numerical checks (`scientific_result_reproducibility` defaults to `not_tested`).
  6. Security & isolation tests (`sandbox/tests/`) + benchmark harness (`benchmarks/evaluation.py`).

---

## 4. Staged Integration Plan (Zero-Surprise Merge Gates)

Do **not** do a big-bang merge at the end. Integrate in 4 incremental gates led by the Integration Owner (Member 2):

### Gate 1 — Vertical Slice: Core Backend + Sandbox (Target: Day 6–7)
**Goal:** `04_hardcoded_path` notebook travels from upload -> static analysis -> baseline fail -> manual/API repair -> fresh passing Docker run -> report, **without AI or Frontend**.
- [ ] Member 2 merges core backend routes, DB, parser, static analyzer, repair engine, and worker into `integration/v1`.
- [ ] Member 4 merges `execution/`, `verification/`, and `sandbox/` into `integration/v1`.
- [ ] Run end-to-end integration test:
  - `GET /api/v1/health` reports `sandbox_available: true`.
  - `POST /api/v1/notebooks` with `04_hardcoded_path.ipynb` + `data.csv`.
  - `POST /api/v1/notebooks/{id}/analyze` (`run_baseline=true, allow_ai=false`) -> baseline fails with `FileNotFoundError`, static finding flags hardcoded path.
  - Apply path repair -> `POST /api/v1/notebooks/{id}/execute` -> passes in fresh container; `Verification` marks issue `resolved`.

### Gate 2 — Plug In AI Engine (Target: Day 8)
**Goal:** Agnes analyzes failures/static findings and produces reviewable `Repair`s, while outages degrade gracefully.
- [ ] Member 3 merges `backend/app/ai_engine/` into `integration/v1`.
- [ ] Verify `POST /analyze` (`allow_ai=true`) stores `AIProposal`s as `Repair(decision="pending")` and links `issue_id`s.
- [ ] Verify `POST /reanalyze` works up to `MAX_AI_REPAIR_ROUNDS=2` (returns `409 REPAIR_LIMIT` on 3rd attempt).
- [ ] Verify AI outage (`401`/`429`/timeout) yields `Analysis(ai_status="unavailable")` with static findings intact.

### Gate 3 — Connect Frontend to Live Backend (Target: Day 9–10)
**Goal:** Disable frontend mock mode; run full user journey in browser (`:5173` -> `:5000`).
- [ ] Verify CORS (`http://localhost:5173`), multipart upload, and binary downloads (`.ipynb`, `.html`, `.zip`).
- [ ] Walk through all 10 views on `04_hardcoded_path` (fixable) AND `05_missing_dependency` / missing dataset (unfixable).
- [ ] Verify `409 STALE_VERSION` / `REPAIR_CONFLICT` UI refresh flow, and `503 SANDBOX_UNAVAILABLE` handling.

### Gate 4 — Hardening, Security, Benchmarks & Demo Freeze (Target: Days 11–14)
- [ ] Run security test suite: network blocked inside container, no backend `.env`/keys visible, no symlink/path traversal on upload or download, orphan container cleanup on crash/timeout.
- [ ] Run `benchmarks/evaluation.py` across 5 -> 30–50 fixtures comparing: (1) manual workflow, (2) deterministic checks + execution, (3) full NotebookGuard. Record TP/FP/FN, denominators, blocked/skipped counts, and timing honestly.
- [ ] Freeze `main` for final demo dry run.

---

## 5. Integration Invariants Checklist (Avoid Classic Bugs)

Every member must verify these invariants in PRs before merging:

1. **IDs & Indices:** Backend generates all UUIDs (`notebook_id`, `version_id`, `cell_id`, `issue_id`, `repair_id`, `execution_id`, `job_id`). `cell_index` is **0-based** in all APIs/DTOs; Frontend displays `cell_index + 1` to users.
2. **Hashes:** `expected_source_sha256` is SHA-256 of UTF-8 normalized cell source computed by Core Backend. Neither AI nor Frontend ever invents or mutates hashes.
3. **Staged Resource Paths:** Uploaded data files are staged as `data/<sanitized_basename>` (and `requirements.txt` at workspace root). Host filesystem paths are **never** returned in any DTO or error message.
4. **Job Status vs Execution Status:** A notebook that crashes with `NameError` or `FileNotFoundError` produces `Execution(status="failed")` inside a **`Job(status="completed")`**! Only infrastructure/worker crashes mark `Job(status="failed")`.
5. **Consent Defaults:** `run_baseline` and `allow_ai` checkboxes default to `false` in the UI and require explicit booleans in `POST /analyze`.
6. **Honest Statuses:** `scientific_result_reproducibility` stays `"not_tested"` unless explicit numerical comparison evidence exists. Never mark an issue `"resolved"` just because a repair was accepted — only `verification.verifier.verify()` marks resolution based on execution checks.
7. **Git Hygiene:** Never commit `.env`, `*.db`, `storage/`, `venv/`, or `node_modules/`.
