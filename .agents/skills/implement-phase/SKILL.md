---
name: implement-phase
description: Implements a single target phase from the NotebookGuard implementation plan, writes scoped unit/integration/contract tests, and runs verification commands. Use when the user asks to implement or build a specific phase or milestone of NotebookGuard.
---

# Implement Phase — NotebookGuard

## Goal
Deliver a clean, scoped implementation of **one** specified phase from the NotebookGuard implementation plan, backed by automated tests and concrete verification output.

## Pre-Flight & Plan Lock
1. Read the project plan (`IMPLEMENTATION_PLAN.md`, `plan.md`, or the plan path named in the prompt). Extract:
   - Target phase ID and name.
   - In-scope deliverables and interfaces (API endpoints, schemas, CLI/UI contracts, service boundaries).
   - Explicit acceptance criteria and out-of-scope items.
   - Upstream dependencies and required environment variables (`.env.example`).
2. Inspect relevant existing modules, types/schemas, config files, and existing test suites before editing code.
3. If the plan conflicts with existing code or omits required contracts, **stop before destructive edits**, list the exact mismatch, and ask or propose the safest path.

## Implementation Rules
1. Build **only** what the target phase requires; defer later-phase features and unrequested broad refactors.
2. Match existing repository conventions (directory layout, naming, error types, logging, validation, and typing).
3. Keep boundaries clean and modular so teammates can integrate against stable interfaces without touching unrelated code.
4. Never hardcode secrets, API keys, or external URLs; use environment variables or config placeholders and document new keys in `.env.example` or docs.

## Mandatory Testing & Verification
1. Write or update **tests** alongside implementation for every new or modified behavior in this phase:
   - **Unit tests:** Core functions, parsers, validators, state transitions, and guard/policy logic.
   - **Edge & failure tests:** Malformed/empty inputs, missing fields, boundary values, unauthorized/invalid states, and error paths.
   - **Integration / contract tests (where applicable):** Route/handler/service round-trips, schema validation, or mocked external dependencies so tests stay deterministic and fast.
2. Execute the project's test runner, linter, and type-checker/build checks (for example `pytest`, `npm test`, `tsc --noEmit`, or repo scripts).
3. Never claim a test passed unless you actually ran it in this session. If a test or command fails or cannot run (for example, missing service or dependency), report the exact command and failure output.

## Output Report
Return a concise, factual report containing:
- **Implemented & Changed Files:** File paths and what changed in each.
- **Tests Added & Verification Results:** Test files/cases added, exact commands run, and pass/fail counts.
- **Acceptance Criteria Status:** Met vs. remaining items for this phase.
- **Assumptions, Env Vars & Next Step:** Any assumptions made, placeholders added, and blockers for the next phase.