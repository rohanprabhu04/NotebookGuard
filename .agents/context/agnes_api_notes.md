# Agnes API Integration Notes (Non-Secret)

Verified from official Agnes AI documentation (`wiki.agnes-ai.com`) on 2026-12-13.
**Never place API keys or passwords in this file.** Store credentials only in `backend/.env`.

## Verified Configuration
- **Developer Console:** https://platform.agnes-ai.com/
- **Base URL:** `https://apihub.agnes-ai.com/v1` (`AGNES_API_BASE_URL`)
- **Chat Completions Endpoint:** `POST /chat/completions`
- **Authentication:** `Authorization: Bearer <AGNES_API_KEY>`
- **Candidate Text Flash Models:**
  - `agnes-3.0-flash` (default MVP text model)
  - `agnes-2.5-flash` (fallback comparison model)
- **Structured JSON Mode:** `"response_format": { "type": "json_object" }`
- **Prompt Version:** `v1.0`

## Pending Live Smoke Test (Requires Individual Key in `backend/.env`)
1. Copy `backend/.env.example` to `backend/.env` and set `AGNES_API_KEY`.
2. Run a minimal authenticated request against `agnes-3.0-flash` and `agnes-2.5-flash`.
3. Compare latency, JSON schema adherence, and proposal quality on the 5 baseline fixtures.
