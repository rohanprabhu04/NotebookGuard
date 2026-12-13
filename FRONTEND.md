# NotebookGuard — Frontend specification

Version 2.0 | Member 1 | Read PROJECT_DETAILS.md and BACKEND.md (canonical DTOs/API).

## 1. Stack and creative freedom
React + Vite, JavaScript or TypeScript (TypeScript recommended), Tailwind CSS, React Router if multiple pages, Fetch or Axios. Recommended TanStack Query for polling/cache, Monaco Editor for Python and diff, React Markdown with raw HTML disabled, Recharts for measured metrics. Optional React Flow, Zustand, Lucide, shadcn/ui, Framer Motion. Developer chooses visual identity, layout, animations and component structure. Prioritize a functional scientific debugging workspace over decorative features.

## 2. Required user experience
| View | MUST show/do |
|---|---|
| Landing | Product purpose, execution vs scientific reproducibility, start audit |
| Upload | .ipynb and optional supporting files, limits, filenames, errors, explicit AI transfer and baseline execution choices |
| Workspace | Notebook metadata, code/markdown/raw cells, stable cell references, saved counts/outputs labeled historical, resource paths |
| Analysis | Real job stages, static/AI/runtime findings, severity/status, evidence, AI unavailable warnings |
| Issue inspector | Affected cell, original source, explanation, assumptions, links to proposals |
| Review | Original vs proposed code or move preview; accept/reject/edit; pending decisions; apply approved IDs only |
| Execution | Selected version, explicit run action, real job stage, errors, cell outcomes, timing, environment |
| Verification | Original vs corrected runs, passed/failed/not_tested checks, remaining risks, scientific result status |
| Report | Evidence, repairs, limitations, environment, download notebook/HTML/ZIP |
| History | Previous notebooks, versions, analyses, executions; reopen selected audit |

Views may be tabs/panels rather than separate pages. SHOULD: side-by-side Monaco diff, filter/search issues, responsive layout, keyboard navigation, dependency graph if backend provides real edges, environment comparison. COULD: theme switch, execution timeline, optional documented score. No invented score, results, progress or graph.

## 3. API configuration and common response
```dotenv
VITE_API_BASE_URL=http://localhost:5000/api/v1
```
Public URL only; never store Agnes key in Vite variables. Use shared client with JSON envelope handling, network error, cancellation on navigation and sensible timeout. All JSON requests set Content-Type application/json; FormData upload lets browser set multipart boundary. Canonical DTO definitions in BACKEND.md section 3 are normative and must be implemented as TypeScript types or validated JS shapes. IDs are opaque; examples short. Cell indexes zero-based in API, display +1. Null means unavailable, not zero.
```json
{"success":true,"data":{},"error":null}
```
```json
{"success":false,"data":null,"error":{"code":"INVALID_NOTEBOOK","message":"The uploaded file is not valid."}}
```

## 4. Complete request/response integration
All paths relative to base URL. N notebook ID, V version ID, A analysis ID, R repair ID, E execution ID, J job ID. Response names refer to exact DTO fields in BACKEND.md; do not invent alternate fields.

| Action | Method/path | Request | Response data |
|---|---|---|---|
| Health | GET /health | none | `{status,sandbox_available,ai_configured}` |
| Upload | POST /notebooks | FormData notebook, repeated files | Notebook (201) |
| List | GET /notebooks | none | `{notebooks:Notebook[]}` |
| Open | GET /notebooks/N | none | Notebook |
| View cells | GET /notebooks/N/cells?version_id=V | none | `{cells:Cell[]}` |
| Analyze | POST /notebooks/N/analyze | `{version_id:V,run_baseline:boolean,allow_ai:boolean}` | Job (202) |
| Poll | GET /jobs/J | none | Job |
| Analysis | GET /notebooks/N/analysis?analysis_id=A | none | Analysis |
| Findings | GET /notebooks/N/issues?analysis_id=A | none | `{issues:Issue[]}` |
| Proposals | GET /notebooks/N/repairs?analysis_id=A | none | `{repairs:Repair[]}` |
| Review | PATCH /repairs/R | `{decision,operations?}` | Repair |
| Apply | POST /notebooks/N/apply-repairs | `{version_id:V,repair_ids:ID[]}` | Version (201) |
| Run | POST /notebooks/N/execute | `{version_id:V}` | Job (202) |
| Run result | GET /executions/E | none | Execution |
| Retry AI (optional) | POST /notebooks/N/reanalyze | `{analysis_id:A,execution_id:E,allow_ai:true}` | Job (202) |
| Verify | GET /notebooks/N/verification?execution_id=E&analysis_id=A | none | Verification |
| Report | GET /notebooks/N/report?execution_id=E&analysis_id=A | none | Report |
| History | GET /notebooks/N/history | none | `{versions:Version[],analyses:Analysis[],executions:Execution[]}` |
| Download notebook | GET /notebooks/N/download?version_id=V&artifact=notebook | none | binary .ipynb |
| Download report | GET /notebooks/N/download?execution_id=E&analysis_id=A&artifact=report | none | HTML |
| Download package | GET /notebooks/N/download?execution_id=E&analysis_id=A&artifact=package | none | ZIP |

### Upload example
```javascript
const form = new FormData();
form.append('notebook', notebookFile);
for (const file of supportingFiles) form.append('files', file);
const response = await fetch(`${base}/notebooks`, {method:'POST', body:form});
const body = await response.json();
if (!response.ok || !body.success) throw new Error(body.error?.message ?? 'Upload failed');
const notebook = body.data;
```
```json
{"success":true,"data":{"notebook_id":"n1","filename":"experiment.ipynb","original_version_id":"v1","current_version_id":"v1","total_cells":3,"code_cells":2,"markdown_cells":1,"created_at":"2026-12-13T00:00:00Z","files":[]},"error":null}
```
### Analysis and polling example
POST analyze body `{"version_id":"v1","run_baseline":true,"allow_ai":true}`. Consent controls default off; explain code/metadata may be sent to Agnes, raw datasets are not sent. Baseline execution requires explicit permission. Job response:
```json
{"success":true,"data":{"job_id":"j1","status":"queued","stage":"queued","result":null,"error":null},"error":null}
```
Poll every 1–2 seconds with backoff on errors. Stop at completed/failed. Completed analysis result contains `analysis_id`; completed execution result contains `execution_id`. Fetch analysis/issues/repairs after completion. A completed job can contain a failed notebook run; show execution status separately. Display AI status unavailable/skipped/invalid_response as warning; keep static findings visible.

### Issue and repair example
```json
{"issue_id":"i1","analysis_id":"a1","version_id":"v1","category":"hardcoded_path","cell_id":"c1","cell_index":0,"severity":"high","status":"confirmed_failure","source":"runtime","message":"Absolute path failed","evidence":["FileNotFoundError"],"explanation":"Use the supplied dataset if it is the intended input.","repair_ids":["r1"]}
```
Repair DTO includes operations, explanation, assumptions, decision and applied_version_id. Render replace_cell as diff against version cell source; move_cell as before/after order. PATCH accept body `{"decision":"accepted"}`; reject uses rejected; edit uses `{"decision":"edited","operations":[...]}` with complete Operation objects preserving expected_source_sha256 from server. Do not generate a new hash or silently change target. Apply body `{"version_id":"v1","repair_ids":["r1"]}` returns new Version. Reload cells for returned version_id. Do not overwrite original view. Handle STALE_VERSION/REPAIR_CONFLICT by refreshing and requiring review again.

### Execution and report example
POST execute body `{"version_id":"v2"}` returns Job. Poll and fetch Execution. Use actual status, completed_code_cells, total_code_cells, failed_cell_id, cells, environment. Verification example:
```json
{"version_id":"v2","execution_id":"e2","baseline_execution_id":"e1","execution_reproducibility":"passed","scientific_result_reproducibility":"not_tested","checks":[{"check_id":"ch1","issue_id":"i1","name":"Dataset path","status":"passed","evidence":["Cell c1 completed"]}]}
```
Fetch report with matching analysis and execution IDs; display baseline null as not tested. Download binary with Blob/object URL and revoke after use; handle JSON errors before downloading. Never label successful execution as original accuracy reproduced.

## 5. State and errors
Keep notebook_id, selected version_id, analysis_id, execution_id and active job_id in route/state. Cache by IDs, not filename; refresh on mutation. Disable duplicate submits while pending. Handle 400 invalid input, 404 missing records, 409 stale/conflict/not ready/active job, 413 upload size, 503 sandbox unavailable, 500 server failure. Offer retry for transient read errors, not automatic duplicate writes. Show empty issues, no repairs, missing baseline, AI unavailable, timeout and blocked states explicitly. Persist only non-sensitive selection state locally. No raw HTML rendering, unsafe SVG or arbitrary notebook JS; escape code and logs, sanitize markdown, render only safe output types. No direct Agnes/database access.

## 6. Development and acceptance
Create Vite app, install chosen libraries, set base URL, run dev server on 5173. Backend on 5000. Build mock client/fixtures matching DTOs exactly; mock mode clearly labeled and disabled in demo. Test upload, analysis polling, AI unavailable, issue selection, accept/reject/edit, stale repair, version change, failed baseline/passed corrected run, blocked execution, report and downloads, reload history. Verify original remains accessible, no fake progress, no secrets in browser bundle, keyboard and responsive usability. Integration owner checks real API end-to-end before adding optional features.

## 7. Revised architecture boundary
All UI requests go to the core backend. Database is internal to BACKEND.md; SANDBOX_VERIFICATION.md describes the execution subsystem, not a second frontend API. Display environment manifest, baseline and selected execution separately. Show infrastructure errors and blocked runs as not tested; show scientific results as not tested unless explicit comparable evidence exists. Never render notebook-generated HTML or trust output as instructions.
