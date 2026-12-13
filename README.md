# NotebookGuard

NotebookGuard diagnoses, repairs, and independently verifies Jupyter notebook reproducibility. It combines AST + Ruff static analysis, optional AI repair proposals (Agnes API), human-in-the-loop patch review, isolated top-to-bottom Docker sandbox execution, and evidence-based verification reports.

## Architecture

- **`frontend/`** — React + TypeScript + Vite + Tailwind CSS UI (Monaco diff review, analysis, verification, HTML/ZIP report export) on `http://localhost:5173`
- **`backend/`** — Flask API (`run.py`), SQLite + atomic local file storage, static analyzer, repair engine, orchestrator, verifier, and background worker (`worker.py`) on `http://127.0.0.1:5000`
- **`sandbox/`** — Pinned Python 3.11 Docker image (`notebookguard-sandbox:dev`) and in-container `nbclient` runner (`runner.py`) with `--network=none`, non-root user, read-only rootfs, and resource limits
- **`benchmarks/`** — 35 benchmark notebooks (`benchmarks/notebooks/`), ground-truth manifests (`benchmarks/ground_truth/`), and evaluation harness (`benchmarks/evaluation.py`)

---

## Prerequisites

- **Git**
- **Python 3.11+**
- **Node.js 18+ & npm**
- **Docker Engine / Docker Desktop** (must be running for sandbox execution and verification; NotebookGuard never falls back to host execution)

---

## Quick Start (After Cloning from GitHub)

### 1. Clone the repository

```bash
git clone <YOUR_GITHUB_REPO_URL> NotebookGuard
cd NotebookGuard
```

### 2. Build the sandbox Docker image

Make sure Docker Desktop / Docker Engine is running, then build the pinned CPU sandbox image:

```bash
docker build -t notebookguard-sandbox:dev sandbox/
```

Verify the image was created:

```bash
docker images notebookguard-sandbox:dev
```

### 3. Configure environment variables

Copy the example environment files for both backend and frontend:

**Windows (PowerShell):**
```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

**macOS / Linux:**
```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```

- By default, `backend/.env` uses local SQLite (`sqlite:///notebookguard.db`), `./storage`, and `SANDBOX_IMAGE=notebookguard-sandbox:dev`.
- **Optional AI repairs:** To enable Agnes AI analysis and repair suggestions, set `AGNES_API_KEY`, `AGNES_MODEL`, and `AGNES_API_BASE_URL` in `backend/.env`. Leave them blank to run deterministic static analysis + sandbox execution without external AI calls.
- Never commit `.env` files or API keys.

### 4. Set up the Python environment & run Backend + Worker

Create and activate a virtual environment, then install backend dependencies:

**Windows (PowerShell):**
```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
```

You need **two terminals** (both with the virtual environment activated) for the backend:

**Terminal 1 — Flask API server (`http://127.0.0.1:5000`):**
```bash
cd backend
python run.py
```

**Terminal 2 — Background job worker:**
```bash
cd backend
python worker.py
```

Check that the API and Docker sandbox are healthy by opening `http://127.0.0.1:5000/api/v1/health` (expected `"sandbox_available": true`).

### 5. Set up and run the Frontend (`http://localhost:5173`)

In a **third terminal**:

```bash
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser.

> **Standalone UI mock mode (no backend/Docker needed):** Set `VITE_USE_MOCKS=true` in `frontend/.env` (or toggle mock mode in the Settings page) to explore the UI with built-in mock fixtures.

---

## Running Tests

### Backend unit & integration tests (no Docker required)

```bash
cd backend
pytest tests/unit tests/integration -v
```

### Sandbox, Security & Gate 1 E2E tests

Run **without Docker** (no-Docker unit & fail-closed tests):
```bash
cd sandbox/tests
pytest -m "not docker" -v
```

Run **full suite including live Docker isolation & Gate 1 E2E tests** (requires `notebookguard-sandbox:dev` built and Docker running):
```bash
cd sandbox/tests
pytest -v
```

### Frontend tests & production build

```bash
cd frontend
npm test
npm run build
```

---

## Running Benchmarks

Run the 35-fixture benchmark evaluation across `manual`, `deterministic`, and `notebookguard` workflows:

```bash
# Offline deterministic static evaluation (records Docker runs as blocked)
python benchmarks/evaluation.py

# Live Docker sandbox execution (add --allow-ai if Agnes credentials are configured)
python benchmarks/evaluation.py --use-docker --output-json benchmark_report.json
```

---

## Security & Scope Notes

- Intended for **controlled local demo inputs**; Docker shares the host kernel and is not a hostile multi-tenant isolation boundary.
- Sandbox containers run with `--network=none`, `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, non-root `sandboxuser`, memory/CPU/PID caps, and wall-clock timeouts.
- Uploaded supporting files are mounted read-only at `/workspace/data/<filename>` (or `/workspace/requirements.txt`), and backend environment variables/secrets are never passed to notebook containers.
