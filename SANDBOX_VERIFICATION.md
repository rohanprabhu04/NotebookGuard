# NotebookGuard — Sandbox and verification specification

Version 2.0 | Member 4 | Read PROJECT_DETAILS.md and BACKEND.md first. Public DTOs and REST endpoints remain canonical in BACKEND.md.

## 1. Purpose, ownership and technology
The sandbox tests execution reproducibility, not scientific truth. Member 4 owns the trusted execution controller, environment inventory, disposable runner, independent verifier and execution benchmarks. Core backend owns IDs, workflow, database, artifact persistence and reports. No separate HTTP service is needed.

| Technology | Responsibility |
|---|---|
| Docker Engine/Desktop and Python Docker SDK | Controlled container lifecycle |
| Python 3.11 (proposed), nbformat, nbclient, ipykernel | Notebook runner inside container |
| NumPy, Pandas, SciPy, scikit-learn, Matplotlib, Seaborn, Joblib | Pinned CPU environment |
| importlib.metadata, hashlib | Package inventory and input hashes |
| Pydantic | Validate execution evidence |
| Python, math.isclose, optional NumPy/Pandas | Trusted verification and comparison |
| Pytest | Unit, Docker integration and security tests |

```text
backend/app/execution/{controller,container_manager,environment_manager,result_collector}.py
backend/app/verification/{verifier,comparator}.py
sandbox/{Dockerfile,runner.py,requirements.txt,tests/}
benchmarks/{notebooks,ground_truth,evaluation.py}
```

## 2. Integration contract (internal Python, not REST)
Use shared Pydantic DTOs from BACKEND.md section 3. Backend generates IDs and validates artifact ownership. The following internal request/result types are not exposed to the browser. Agree these interfaces before coding.

```python
get_environment(profile: str) -> Environment
execute_version(version, files, profile) -> Execution
verify(execution, baseline, issues, repairs) -> Verification
```

The execution adapter above receives a validated version and file records plus profile (initially `cpu-ml`). Internally it constructs an ExecutionRequest with execution_id, version_id, notebook storage reference, resource references (relative_path, storage_key, sha256), profile, image_id, cell_timeout_seconds, run_timeout_seconds, memory, cpus and pids. The orchestrator allocates execution_id before dispatch; pass it through the trusted version/job context or explicit keyword argument agreed with backend. Return Execution DTO plus private artifact keys through a typed internal result wrapper; the public Execution DTO must remain unchanged. Backend alone persists records. No user-provided host paths or arbitrary Docker options. Environment inventory before a run uses empty resource_hashes; each actual run records exact input hashes. Unknown or unavailable profile must fail closed.

Example returned Execution (abbreviated; all canonical fields required in actual implementation):
```json
{"execution_id":"e1","version_id":"v1","status":"failed","total_code_cells":3,"completed_code_cells":1,"failed_cell_id":"c2","error":"FileNotFoundError","duration_ms":1800,"cells":[{"cell_id":"c1","status":"passed","duration_ms":300,"error":null,"output_excerpt":null},{"cell_id":"c2","status":"failed","duration_ms":50,"error":"FileNotFoundError","output_excerpt":null},{"cell_id":"c3","status":"not_run","duration_ms":null,"error":null,"output_excerpt":null}],"environment":null}
```
Environment is null only when inventory could not be collected; a normal completed run must include it. Use the exact shared status enums. `failed` means notebook error, `timeout` means execution deadline, `blocked` means policy/precondition prevented execution, `error` means infrastructure failure. A failed notebook is still a completed orchestration job if evidence was successfully collected.

## 3. Environment management
MUST build one pinned CPU image before integrating. Record immutable image ID/digest, Python version, platform, installed distribution versions, network policy and resource hashes. Inspect target image, not Flask interpreter. Build packages only from team-reviewed requirements outside the untrusted execution path. Uploaded requirements are evidence, not commands to install. Unsupported packages and unavailable resources remain visible. Baseline and corrected runs must use identical environment and resource hashes for direct comparison; otherwise report the difference. SHOULD provide a tested environment manifest and export installed versions without claiming they are the original author's versions. COULD add prebuilt profiles after MVP.

## 4. Execution lifecycle
1. Validate notebook version and approved resource references; verify hashes and create unique run workspace.
2. Stage read-only inputs with the canonical relative paths (`data/<basename>`, requirements.txt at root). Use a separate writable bounded work/output area; copy notebook into work area as needed. Ensure relative paths resolve consistently from the notebook working directory.
3. Start fresh container with fixed entrypoint and resource policy; never interpolate notebook text into host shell commands.
4. Start fresh Python kernel; execute displayed code cells in order with nbclient, allow_errors=False. Capture actual cell events, timings, partial outputs and errors; mark unattempted cells not_run.
5. Enforce independent wall-clock timeout in trusted controller even if runner stops responding. Kill container on timeout; collect bounded evidence if available.
6. Validate output schema, expected cell IDs, counts, file types, size and path containment. Collect executed notebook and sanitized logs. Persist through backend only.
7. Always remove container and temporary resources in finally; handle orphaned containers on restart using application labels. Never remove unrelated containers.

## 5. Mandatory isolation requirements
Build image with pinned Python and CPU scientific packages plus nbclient/ipykernel. Capture image ID, Python/platform, installed distributions and input hashes. Each run gets a new container and fresh kernel; mount only dedicated read-only input and bounded output workspace, no host root, Docker socket, DB, secrets or network. Non-root user, read-only root filesystem where feasible, tmpfs for required temporary dirs, drop capabilities, no-new-privileges, memory/CPU/PID limits, wall timeout and per-cell timeout. No arbitrary pip installs or shell commands on host; unsupported dependencies reported. Use fixed command arguments (no shell interpolation). Run nbclient with allow_errors=False; capture partial notebook and traceback on failure, mark remaining cells not_run. Enforce output/log limits, sanitize outputs, kill/remove container in finally, clean temporary resources. Treat container outputs as untrusted, validate result schema and paths; do not trust arbitrary notebook claims. Docker is not sufficient for hostile public multi-tenant execution; demo with controlled inputs only.

## 6. Verification semantics
Use actual runner outcome and evidence. Passed means all code cells completed in recorded environment; failed means observed execution failure/timeout; blocked/infrastructure error means not_tested. Confirm issue resolution only with relevant check evidence; unrelated successful execution is not proof all risks resolved. Scientific result status defaults not_tested; optional explicit metric comparison with documented tolerance and reference. Return Verification DTO to core backend; report generation is not owned by sandbox.


## 7. Security and evidence integrity
MUST use controlled local demo inputs; Docker shares a kernel and is not a sufficient hostile multi-tenant boundary. Do not expose Docker daemon/socket to notebooks or public API. Prefer dedicated local worker with restricted Docker access; never give the notebook container access to backend environment variables. No privileged mode, host networking, host PID namespace, device passthrough or broad host mounts. Enforce non-root, no-new-privileges, dropped capabilities, default seccomp and platform security policy where available. Use bounded writable storage (verify actual quota support; a bind mount alone is not a quota), bounded logs and tmpfs; if limits cannot be enforced, restrict demo inputs and disclose limitation. Validate regular files without following symlinks, reject traversal and unexpected artifacts. Do not deserialize pickle or execute generated output on host. Treat all in-container result files and cell output as potentially fabricated by notebook code; correlate with controller-observed exit, timeout and expected execution events. This MVP does not provide tamper-proof attestation against adversarial notebooks. Do not claim verified success for inconsistent or missing evidence.

Proposed defaults from BACKEND.md: 2 GB RAM, 2 CPUs, 128 PIDs, 60 seconds per cell, 180 seconds wall time, one concurrent worker. Confirm on actual hardware. Test network denial, credential isolation, cleanup and output limits before accepting uploaded notebooks. If Docker unavailable, return blocked/error; never fall back to host execution.

## 8. Verification checks
| Check | Pass condition | Otherwise |
|---|---|---|
| Clean execution | All expected code cells complete in recorded fresh environment | failed for notebook failure/timeout; not_tested for blocked/infrastructure error |
| Previously failing cell | Relevant cell reached and succeeds after approved repair, with comparable inputs | failed or not_tested if not reached |
| Missing resource | Referenced approved resource available and relevant operation succeeds | failed or not_tested |
| Dependency | Relevant import succeeds in target image | failed or not_tested |
| Numerical result | Explicit comparable reference and documented metric/tolerance | not_tested if absent; failed if outside tolerance |

Each Check includes check_id, issue_id (nullable), name, status and evidence strings. Verification includes selected execution_id, version_id, baseline_execution_id, execution_reproducibility, scientific_result_reproducibility and checks. Only mark an issue resolved when a relevant check passes; do not treat unexecuted branches or unrelated success as proof. Scientific result status defaults not_tested. Repeated runs are SHOULD, not required for basic execution reproducibility; use separate fresh containers and documented tolerance. Never infer scientific validity from matching metrics.

## 9. Testing and benchmarking
MUST test clean notebook, undefined variable, wrong order, hardcoded path with supplied dataset, missing dependency, missing dataset, timeout, unavailable Docker, invalid output, fresh kernel state, resource isolation, cleanup on failure and baseline/corrected comparison. Use synthetic controlled fixtures for security checks. Test that rejected repairs do not change inputs and original hashes stay intact (joint backend test). Unit-test verifier independently with passed, failed, blocked, timeout and mismatched environment evidence. Benchmark manual debugging, deterministic checks + execution, and full Agnes workflow under comparable conditions; record denominators, blocked cases, elapsed time including review, successful clean runs and verified repair rate. Expand five initial fixtures toward 30–50 if time permits. No invented results.

## 10. Development and acceptance
First build a standalone runner proof of concept with a clean and a failing notebook. Next integrate controller and environment inventory with backend using shared DTOs. Then demonstrate original failure → approved path repair → fresh passing execution → report. Add repeated-run comparison, environment profiles, richer timing and progress only after core works. Provide Docker build/run instructions, pinned dependencies, fixtures and tests. Definition of done: real execution evidence returned through backend, original untouched, fresh kernel/container per run, no credentials/network, bounded resources and cleanup tested, accurate verification statuses, report integration working. Actual Docker settings, image compatibility and security behavior remain to be validated on team machines.
