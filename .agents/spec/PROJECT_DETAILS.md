# NotebookGuard — Project details

Version 2.0 • Proposed team implementation baseline • AI for Science and Physical AI hackathon

## 1. Product and problem
NotebookGuard is an AI-powered Jupyter Notebook reproducibility auditor. Its primary user is an ML researcher attempting to reproduce another researcher's shared Python experiment. The bottleneck is time spent diagnosing undocumented dependencies, hidden kernel state, incorrect cell order and machine-specific resources. The primary outcome is the proportion of notebooks that execute successfully in a fresh, controlled environment; secondary outcome is time to reproduce, including human review.

A notebook may contain saved successful outputs even though its current source fails on Run All. NotebookGuard inspects the source, tests execution, uses Agnes to explain contextual problems and propose repairs, obtains researcher approval, and independently tests a corrected copy. Execution reproducibility is not proof of numerical reproducibility or scientific correctness.

## 2. Scope and priorities
MUST: Python Jupyter v4 notebooks, CPU-based classical ML, optional local datasets and requirements files, static analysis, baseline execution when permitted, Agnes contextual analysis, review/approval, immutable versions, environment manifest, clean corrected execution, evidence-based report and downloads. Basic history is required. SHOULD: side-by-side diff, bounded repair loop, dependency graph, transparent score. COULD: repeated-run numerical comparisons, additional prebuilt environments, richer visualizations. No arbitrary package installation, GPU workloads, remote datasets, automatic scientific methodology changes or public multi-tenant deployment in MVP.

| Risk | Example | Evidence |
|---|---|---|
| Hidden state | model used but never defined | AST/Ruff suspicion; fresh kernel NameError |
| Cell order | training before split | definition/use relationship; execution failure |
| Dependencies | missing xgboost | import inventory and target environment; runtime error |
| Hardcoded paths | C:/Users/A/data.csv | literal path; FileNotFoundError |
| Missing resources | absent dataset/checkpoint | uploaded resource inventory |
| Randomness | unseeded train_test_split | heuristic; not proof of differing results |
| Output consistency | changed accuracy | optional explicit numerical comparison |

## 3. Architecture and technologies
```text
React/Vite/Tailwind -- HTTP JSON/multipart --> Flask API + worker
                                              |-- nbformat parser
                                              |-- AST + Ruff + dependency checks
                                              |-- AI engine -- HTTPS --> Agnes
                                              |-- repair / report
                                              |-- trusted execution controller + verifier
                                              |-- SQLAlchemy --> SQLite + filesystem
                                              `-- Docker --> nbclient + ipykernel
```
Frontend never accesses Agnes, SQLite or Docker directly. AI engine is a Python module, not a separately deployed service or trained model. Backend uses Python 3.11 as proposed baseline, Pydantic schemas, python-dotenv, pytest, packaging, difflib, Jinja2 and zipfile. Sandbox uses pinned CPU libraries (NumPy, Pandas, SciPy, scikit-learn, Matplotlib, Seaborn, Joblib). Database uses SQLite and SQLAlchemy; migrations recommended. Frontend may use Monaco, TanStack Query, Recharts and React Flow. No Redis required initially: one persistent local worker suffices.

## 4. End-to-end workflow
1. Upload notebook and supporting files; validate and preserve original bytes; assign notebook/version IDs and hashes.
2. Parse cells, metadata, imports, execution counts and saved outputs without executing code.
3. Start analysis job: static checks and original baseline execution if explicitly authorized and sandbox available. Record skipped/blocked baseline honestly.
4. Send minimized, consented context and evidence to Agnes; validate returned findings and repair proposals. If unavailable, preserve deterministic findings and show degraded status.
5. Display issues, evidence, uncertainty, code diff and review controls. Researcher accepts, rejects or edits repairs.
6. Apply only approved changes against the exact source version; create new immutable version, clear stale outputs.
7. Execute selected version in a new restricted container and kernel; collect real outputs, failures, timings and environment.
8. Verify checks independently. Optional further repair requires new review and a maximum of two additional AI repair rounds.
9. Produce report with before/after evidence, remaining risks, environment and explicit untested scientific results; download artifacts.

## 5. Trust and security
Agnes proposes and explains; execution verifies. Static findings are potential risks, not proven failures. A successful run establishes execution only in the recorded environment. Never invent original datasets, versions, hyperparameters or results. Missing scientific information requires human input. Treat notebook code, markdown, outputs and AI responses as untrusted. Explicitly disclose external AI transfer and obtain consent. Do not send secrets or raw datasets. Run uploaded code only in restricted containers with no network, no credentials, non-root, resource limits and cleanup. Docker alone is not a complete security boundary; use a controlled local demo, not an unrestricted public service.

## 6. Team and integration rules
| Owner | Deliverables |
|---|---|
| Member 1 | Frontend, API client, UI tests |
| Member 2 | Flask, parser, static/dependency checks, repair, orchestration, database/storage, reports |
| Member 3 | Agnes client, context, prompts, validated proposals |
| Member 4 | Docker controller, environment, runner, verification, security tests, benchmark |

BACKEND.md owns public API and shared DTOs; AI_ENGINE.md owns internal AI interface; BACKEND.md also owns persistence; SANDBOX_VERIFICATION.md owns execution and verification interfaces; FRONTEND.md consumes the API. Any breaking contract change requires all affected owners to agree and update both documents and tests. Use feature branches, pull requests and one integration owner. Mock interfaces must match real contracts; never show mock results as real. Developers can choose internal algorithms, UI styles and extensions without changing shared interfaces.

## 7. Evaluation and demonstration
Create five initial fixtures: working, undefined variable, wrong order, hardcoded path, missing dependency. Expand toward 30–50 realistic and injected notebooks with ground truth, clean controls, affected cells, expected repairs and expected execution. Compare manual workflow, deterministic checks + execution without Agnes, and full NotebookGuard using the same environment, time budget and review rules. Record precision TP/(TP+FP), recall TP/(TP+FN), accepted/proposed repairs, verified/accepted repairs, successful/attempted notebooks, total time including review, API calls and cost. Report blocked/skipped cases separately and disclose denominators. No fabricated results. Demo a real failing baseline, evidence, approved repair, fresh passing run and report; also show an unfixable missing resource.

## 8. Development milestones
Days 1–2: confirm Agnes access and sandbox, fixtures and shared contracts. Days 3–4: parser/static checks and database; sandbox and AI prototypes in parallel. Days 5–6: AI and review. Days 7–8: repair, execution and verification. Days 9–10: UI integration. Days 11–12: benchmark and false-positive reduction. Days 13–14: polish and demo. Parallelize after agreeing contracts; integrate one vertical slice (hardcoded path failure → approved fix → passing fresh run) as soon as all four prototypes work, before expanding features. Narrow scope if feasibility fails.

## 9. Definition of done
A real notebook can travel through the full workflow without manual database edits or fake results. Original bytes remain intact; decisions and execution evidence persist; unavailable AI and blocked execution are visible; corrected notebook and report are downloadable; security and integration tests pass. Optional features cannot block MVP.

## 10. Basis and open decisions
Based on the team's initial NotebookGuard draft and subsequent architecture discussion. Baseline-before-repair, API consent, versioned REST contract, resource limits and single-worker design are proposed implementation decisions. Agnes endpoint, model ID, authentication, account limits and actual library pins must be verified before live integration. See AI_ENGINE.md for official resources. No implementation or benchmark results are claimed by these specifications.

## 11. Ownership and trust boundaries
Core backend is the only application database writer and owns workflow transitions. AI and trusted sandbox controller are Python modules, not separate HTTP services. The runner alone executes uploaded code inside a disposable container; the trusted verifier runs outside it. Member 4 owns both controller and runner, not the database. The controller receives only explicit artifact references and limits; the container receives no backend credentials. Treat all runner outputs as untrusted, even when the container exits successfully. See SANDBOX_VERIFICATION.md for the internal contract and controlled-demo security limitations.
