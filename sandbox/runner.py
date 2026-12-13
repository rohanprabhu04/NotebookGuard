"""Isolated in-container notebook runner using nbclient + ipykernel (Owner: Member 4).

Executes displayed code cells in order with allow_errors=False.
All outputs produced here are treated as untrusted by the host controller.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import nbformat

SCHEMA_VERSION = "1.0"
MAX_ERROR_CHARS = 2000
MAX_EXCERPT_CHARS = 1000
MAX_TRACEBACK_FRAMES = 8

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_text(text: str, max_chars: int) -> str:
    """Strip ANSI codes and non-printable control characters, then bound length."""
    cleaned = _ANSI_ESCAPE_RE.sub("", text)
    cleaned = _CTRL_CHARS_RE.sub("", cleaned)
    cleaned = cleaned.strip()
    if len(cleaned) > max_chars:
        suffix = "\n... [truncated]"
        if max_chars <= len(suffix):
            return cleaned[:max_chars]
        return cleaned[: max_chars - len(suffix)] + suffix
    return cleaned


def _flatten_text(value: Any) -> str:
    if isinstance(value, list):
        return "".join(str(item) for item in value)
    if value is None:
        return ""
    return str(value)


def _extract_output_excerpt(outputs: list[Any]) -> str | None:
    """Extract a bounded plain-text excerpt from safe cell outputs."""
    parts: list[str] = []
    for out in outputs:
        if not isinstance(out, dict):
            continue
        otype = out.get("output_type")
        if otype == "stream":
            txt = _flatten_text(out.get("text"))
            if txt.strip():
                parts.append(txt)
        elif otype in ("execute_result", "display_data"):
            data = out.get("data")
            if isinstance(data, dict) and "text/plain" in data:
                txt = _flatten_text(data["text/plain"])
                if txt.strip():
                    parts.append(txt)
    if not parts:
        return None
    joined = _clean_text("\n".join(parts), MAX_EXCERPT_CHARS)
    return joined or None


def _extract_cell_error(cell: Any, exc: Exception) -> str:
    """Extract a clean, bounded error summary from a failed cell's outputs or exception."""
    for out in reversed(cell.get("outputs", [])):
        if isinstance(out, dict) and out.get("output_type") == "error":
            ename = str(out.get("ename") or "Error").strip()
            evalue = str(out.get("evalue") or "").strip()
            headline = f"{ename}: {evalue}" if evalue else ename
            tb_raw = out.get("traceback")
            if isinstance(tb_raw, list) and tb_raw:
                tb_lines = [_clean_text(str(line), MAX_ERROR_CHARS) for line in tb_raw[-MAX_TRACEBACK_FRAMES:]]
                tb_text = "\n".join(line for line in tb_lines if line)
                if tb_text:
                    return _clean_text(f"{headline}\n{tb_text}", MAX_ERROR_CHARS)
            return _clean_text(headline, MAX_ERROR_CHARS)

    raw_msg = str(exc).strip()
    if raw_msg:
        # Take the concise tail if nbclient includes full cell source preamble
        lines = [ln for ln in _ANSI_ESCAPE_RE.sub("", raw_msg).splitlines() if ln.strip()]
        if lines:
            tail = "\n".join(lines[-MAX_TRACEBACK_FRAMES:])
            return _clean_text(tail, MAX_ERROR_CHARS)
    return _clean_text(f"{type(exc).__name__}: Cell execution failed", MAX_ERROR_CHARS)


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def execute_notebook(
    input_path: Path,
    output_notebook_path: Path,
    output_result_path: Path,
    *,
    workdir: Path = Path("/workspace"),
    cell_timeout: int = 60,
    kernel_name: str = "python3",
) -> tuple[dict[str, Any], int]:
    """Execute code cells in displayed order with a fresh kernel and write artifacts.

    Returns ``(result_payload, exit_code)``. Exit code is ``0`` whenever the
    runner completed notebook inspection/execution (including notebook code
    failures), and non-zero only for runner/kernel infrastructure failures.
    """
    run_start = time.monotonic()

    try:
        nb = nbformat.read(str(input_path), as_version=4)
    except Exception as exc:
        duration_ms = max(0, int(round((time.monotonic() - run_start) * 1000)))
        payload = {
            "schema_version": SCHEMA_VERSION,
            "status": "error",
            "duration_ms": duration_ms,
            "total_code_cells": 0,
            "completed_code_cells": 0,
            "failed_cell_index": None,
            "failed_cell_id": None,
            "error": _clean_text(f"Invalid input notebook: {exc}", MAX_ERROR_CHARS),
            "cells": [],
        }
        _atomic_write_text(output_result_path, json.dumps(payload, indent=2))
        return payload, 2

    code_cells: list[tuple[int, Any, str | None]] = []
    cell_records: list[dict[str, Any]] = []
    for idx, cell in enumerate(nb.cells):
        if cell.get("cell_type") == "code":
            # Always discard pre-existing saved outputs and counts before execution.
            cell["outputs"] = []
            cell["execution_count"] = None
            raw_cid = cell.get("id")
            cid = str(raw_cid) if isinstance(raw_cid, str) and raw_cid else None
            code_cells.append((idx, cell, cid))
            cell_records.append(
                {
                    "cell_index": idx,
                    "cell_id": cid,
                    "status": "not_run",
                    "duration_ms": None,
                    "error": None,
                    "output_excerpt": None,
                }
            )

    total_code_cells = len(code_cells)
    completed_code_cells = 0
    failed_cell_index: int | None = None
    failed_cell_id: str | None = None
    run_status = "passed"
    run_error: str | None = None
    exit_code = 0

    if total_code_cells > 0:
        import nbclient
        from nbclient.exceptions import CellExecutionError, CellTimeoutError, DeadKernelError

        prev_cwd = Path.cwd()
        resolved_workdir = workdir.resolve()
        if resolved_workdir.is_dir():
            os.chdir(resolved_workdir)

        client = nbclient.NotebookClient(
            nb,
            timeout=cell_timeout,
            kernel_name=kernel_name,
            allow_errors=False,
            resources={"metadata": {"path": str(resolved_workdir)}},
        )
        try:
            with client.setup_kernel():
                for pos, (nb_idx, cell, cid) in enumerate(code_cells):
                    cell_start = time.monotonic()
                    try:
                        client.execute_cell(cell, nb_idx, execution_count=pos + 1)
                    except (CellTimeoutError, TimeoutError) as exc:
                        cell_ms = max(0, int(round((time.monotonic() - cell_start) * 1000)))
                        err_text = _clean_text(
                            f"CellTimeoutError: Cell timed out after {cell_timeout}s ({exc})",
                            MAX_ERROR_CHARS,
                        )
                        cell_records[pos].update(
                            {
                                "status": "failed",
                                "duration_ms": cell_ms,
                                "error": err_text,
                                "output_excerpt": _extract_output_excerpt(cell.get("outputs", [])),
                            }
                        )
                        run_status = "timeout"
                        failed_cell_index = nb_idx
                        failed_cell_id = cid
                        run_error = err_text
                        break
                    except DeadKernelError as exc:
                        cell_ms = max(0, int(round((time.monotonic() - cell_start) * 1000)))
                        err_text = _clean_text(f"DeadKernelError: {exc}", MAX_ERROR_CHARS)
                        cell_records[pos].update(
                            {
                                "status": "failed",
                                "duration_ms": cell_ms,
                                "error": err_text,
                                "output_excerpt": _extract_output_excerpt(cell.get("outputs", [])),
                            }
                        )
                        run_status = "failed"
                        failed_cell_index = nb_idx
                        failed_cell_id = cid
                        run_error = err_text
                        break
                    except CellExecutionError as exc:
                        cell_ms = max(0, int(round((time.monotonic() - cell_start) * 1000)))
                        err_text = _extract_cell_error(cell, exc)
                        cell_records[pos].update(
                            {
                                "status": "failed",
                                "duration_ms": cell_ms,
                                "error": err_text,
                                "output_excerpt": _extract_output_excerpt(cell.get("outputs", [])),
                            }
                        )
                        run_status = "failed"
                        failed_cell_index = nb_idx
                        failed_cell_id = cid
                        run_error = err_text.splitlines()[0] if err_text else "Cell execution failed"
                        break
                    except Exception as exc:
                        cell_ms = max(0, int(round((time.monotonic() - cell_start) * 1000)))
                        err_text = _extract_cell_error(cell, exc)
                        cell_records[pos].update(
                            {
                                "status": "failed",
                                "duration_ms": cell_ms,
                                "error": err_text,
                                "output_excerpt": _extract_output_excerpt(cell.get("outputs", [])),
                            }
                        )
                        run_status = "failed"
                        failed_cell_index = nb_idx
                        failed_cell_id = cid
                        run_error = err_text.splitlines()[0] if err_text else "Cell execution failed"
                        break
                    else:
                        cell_ms = max(0, int(round((time.monotonic() - cell_start) * 1000)))
                        cell_records[pos].update(
                            {
                                "status": "passed",
                                "duration_ms": cell_ms,
                                "error": None,
                                "output_excerpt": _extract_output_excerpt(cell.get("outputs", [])),
                            }
                        )
                        completed_code_cells += 1
        except Exception as exc:
            run_status = "error"
            run_error = _clean_text(f"Kernel startup failure: {type(exc).__name__}: {exc}", MAX_ERROR_CHARS)
            exit_code = 2
        finally:
            if prev_cwd.is_dir():
                os.chdir(prev_cwd)

    duration_ms = max(0, int(round((time.monotonic() - run_start) * 1000)))
    payload = {
        "schema_version": SCHEMA_VERSION,
        "status": run_status,
        "duration_ms": duration_ms,
        "total_code_cells": total_code_cells,
        "completed_code_cells": completed_code_cells,
        "failed_cell_index": failed_cell_index,
        "failed_cell_id": failed_cell_id,
        "error": run_error,
        "cells": cell_records,
    }

    _atomic_write_text(output_notebook_path, nbformat.writes(nb))
    _atomic_write_text(output_result_path, json.dumps(payload, indent=2))
    return payload, exit_code


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NotebookGuard isolated notebook runner")
    parser.add_argument("--input", type=Path, default=Path("/work/input.ipynb"))
    parser.add_argument("--output-notebook", type=Path, default=Path("/work/out/executed.ipynb"))
    parser.add_argument("--output-result", type=Path, default=Path("/work/out/result.json"))
    parser.add_argument("--workdir", type=Path, default=Path("/workspace"))
    parser.add_argument("--cell-timeout", type=int, default=60)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.cell_timeout <= 0:
        print("--cell-timeout must be positive", file=sys.stderr)
        return 2
    _, exit_code = execute_notebook(
        input_path=args.input,
        output_notebook_path=args.output_notebook,
        output_result_path=args.output_result,
        workdir=args.workdir,
        cell_timeout=args.cell_timeout,
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
