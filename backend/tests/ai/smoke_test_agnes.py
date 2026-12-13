"""Manual live smoke test for Agnes API (Owner: Member 3).

Run only after placing your personal AGNES_API_KEY in backend/.env:
    python backend/tests/ai/smoke_test_agnes.py
Never commit keys or raw prompts.
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ai_engine import AgnesClient, AgnesConfig, analyze
from app.schemas.dtos import AIContext, Cell, FileInfo, Issue


def main() -> int:
    cfg = AgnesConfig.from_env()
    if not cfg.is_configured:
        print("AGNES_API_KEY is not set in environment or backend/.env. Skipping live smoke test.")
        return 1

    ctx = AIContext(
        notebook_id="smoke-n1",
        version_id="smoke-v1",
        cells=[
            Cell(
                cell_id="c1",
                cell_index=0,
                cell_type="code",
                source="import pandas as pd",
                execution_count=1,
                saved_outputs=[],
            ),
            Cell(
                cell_id="c2",
                cell_index=1,
                cell_type="code",
                source="df = pd.read_csv('C:/Users/demo/dataset.csv')\nprint(df.head())",
                execution_count=2,
                saved_outputs=[],
            ),
        ],
        static_findings=[
            Issue(
                issue_id="i1",
                analysis_id="smoke-a1",
                version_id="smoke-v1",
                category="hardcoded_path",
                cell_id="c2",
                cell_index=1,
                severity="high",
                status="potential",
                source="static",
                message="Hardcoded user path detected",
                evidence=["Literal path C:/Users/demo/dataset.csv"],
                explanation=None,
                repair_ids=[],
            )
        ],
        available_files=[
            FileInfo(
                file_id="f1",
                relative_path="data/dataset.csv",
                size_bytes=512,
                sha256="deadbeef",
            )
        ],
        environment=None,
        execution=None,
        prior_repairs=[],
        allow_ai=True,
    )

    result = analyze(ctx, client=AgnesClient(cfg), use_cache=False)
    print(f"status={result.status} warnings={result.warnings} usage={result.usage}")
    for idx, prop in enumerate(result.proposals, start=1):
        print(f"Proposal {idx}: [{prop.category}] {prop.message} -> ops={len(prop.operations)}")
    return 0 if result.status == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
