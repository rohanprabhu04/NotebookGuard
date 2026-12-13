---
name: review-code
description: Audits NotebookGuard code and test changes against phase requirements, correctness, security, reliability, maintainability, and test coverage. Use when the user asks for a code review, PR/diff check, bug hunt, or test audit.
---

# Review Code — NotebookGuard

## Goal
Find real bugs, security gaps, regressions, and missing tests before merging or starting the next phase, without silently rewriting unrelated code.

## Scope & Context
1. Determine review scope: git diff / staged changes, a specific phase's files, or named modules.
2. Read the implementation plan and relevant tests for those files to check behavioral alignment and coverage.
3. Run existing tests or targeted checks if needed to verify suspicious behavior rather than guessing.

## Review Checklist
1. **Phase Alignment & Correctness:** Does logic match the target phase's requirements and contracts? Are off-by-one errors, null/undefined cases, async/race issues, or bad state transitions present?
2. **Test Coverage & Quality:**
   - Are new behaviors and edge cases covered by meaningful assertions (not trivial tautologies or over-mocked tests that hide real bugs)?
   - Are failure/error paths and boundary conditions tested?
   - Are tests deterministic and isolated (no reliance on live network or uncleaned global state)?
3. **Security & Data Handling:** Check input validation, auth/access checks, injection risks, path traversal, unsafe deserialization, leaked secrets/tokens, and unsafe logging.
4. **Reliability & Performance:** Check error propagation, timeouts/retries, resource cleanup, N+1 queries, and hot-path bottlenecks that could break a live hackathon demo.
5. **Maintainability & Contracts:** Flag tight coupling, duplicated logic, unclear types/payloads, or undocumented breaking changes for teammates.

## Finding Format & Verdict
Group findings by severity and cite exact **file path + line/symbol** for every claim:
- **Blocker / Bug:** Broken logic, security flaws, data corruption, or failing/missing critical tests that block merge.
- **Warning / Edge Case:** Risky edge cases, brittle tests, error-handling gaps, or performance risks.
- **Suggestion / Polish:** Cleanups or small improvements (explicitly separate style preferences from bugs).

Conclude with:
- **Verdict:** `Ready to proceed`, `Fix blockers first`, or `Needs discussion`.
- **Top Action:** The single highest-leverage fix or missing test to write next.

## Constraints
- Do **not** apply code edits during a review unless the user explicitly asks you to fix issues.
- Ground every finding in inspected code or command output; state clearly if something could not be verified.