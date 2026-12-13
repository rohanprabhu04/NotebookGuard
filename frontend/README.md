# NotebookGuard Frontend (Owner: Member 1)

React + Vite + Tailwind CSS (TypeScript recommended).
See `../.agents/spec/FRONTEND.md` and `../.agents/spec/BACKEND.md` for full UI requirements and normative DTOs.

## Setup
1. Initialize Vite + React + TypeScript + Tailwind inside `frontend/` (preserving `src/types/api.ts`, `src/api/client.ts`, `src/mocks/fixtures.ts`, and `.env.example`).
2. Copy `.env.example` to `.env` (`VITE_API_BASE_URL=http://localhost:5000/api/v1`).
3. Develop UI views against `src/mocks/fixtures.ts` in parallel while backend/AI/sandbox are built, then disable mock mode for integrated testing on `http://localhost:5173`.
