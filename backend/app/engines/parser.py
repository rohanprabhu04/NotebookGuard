"""Jupyter nbformat v4 parser (Owner: Member 2)."""

from __future__ import annotations

import base64
import binascii
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import nbformat

from app.schemas.dtos import Cell, CellType
from app.services.storage_service import normalize_source

MAX_OUTPUTS_PER_CELL = 10
MAX_TEXT_OUTPUT_CHARS = 8_000
MAX_IMAGE_OUTPUT_BYTES = 256 * 1024
_SAFE_CELL_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_PYTHON_LANG_NAMES = {"python", "python3", "py", ""}
_PYTHON_KERNEL_PREFIXES = ("python", "conda-env-", "venv")


class NotebookParseError(Exception):
    """Raised when an uploaded notebook is malformed or unsupported."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ParsedNotebook:
    cells: list[Cell]
    total_cells: int
    code_cells: int
    markdown_cells: int
    raw_cells: int


def _sanitize_text(text: str) -> str:
    if len(text) > MAX_TEXT_OUTPUT_CHARS:
        return text[:MAX_TEXT_OUTPUT_CHARS] + "\n... [truncated]"
    return text


def _flatten_text(val: Any) -> str:
    if isinstance(val, list):
        return "".join(str(x) for x in val)
    if val is None:
        return ""
    return str(val)


def _sanitize_saved_outputs(raw_outputs: Any) -> list[dict[str, Any]]:
    """Keep only safe text and validated raster image outputs (no HTML/SVG/JS)."""
    if not isinstance(raw_outputs, list):
        return []

    sanitized: list[dict[str, Any]] = []
    for out in raw_outputs[:MAX_OUTPUTS_PER_CELL]:
        if not isinstance(out, dict):
            continue
        output_type = out.get("output_type")
        if output_type == "stream":
            sanitized.append(
                {
                    "output_type": "stream",
                    "name": "stderr" if out.get("name") == "stderr" else "stdout",
                    "text": _sanitize_text(_flatten_text(out.get("text"))),
                }
            )
        elif output_type in ("execute_result", "display_data"):
            data = out.get("data")
            if not isinstance(data, dict):
                continue
            safe_data: dict[str, str] = {}
            if "text/plain" in data:
                safe_data["text/plain"] = _sanitize_text(_flatten_text(data["text/plain"]))
            for mime in ("image/png", "image/jpeg"):
                if mime in data:
                    raw_b64 = _flatten_text(data[mime]).strip()
                    try:
                        decoded = base64.b64decode(raw_b64, validate=True)
                    except (binascii.Error, ValueError):
                        continue
                    if len(decoded) <= MAX_IMAGE_OUTPUT_BYTES:
                        safe_data[mime] = base64.b64encode(decoded).decode("ascii")
            if safe_data:
                entry: dict[str, Any] = {
                    "output_type": output_type,
                    "data": safe_data,
                }
                if output_type == "execute_result" and isinstance(
                    out.get("execution_count"), int
                ):
                    entry["execution_count"] = out["execution_count"]
                sanitized.append(entry)
        elif output_type == "error":
            tb = out.get("traceback")
            tb_list = (
                [_sanitize_text(str(line)) for line in tb[:20]]
                if isinstance(tb, list)
                else []
            )
            sanitized.append(
                {
                    "output_type": "error",
                    "ename": str(out.get("ename", "Error"))[:200],
                    "evalue": str(out.get("evalue", ""))[:1000],
                    "traceback": tb_list,
                }
            )
    return sanitized


def _validate_python_kernel(nb: nbformat.NotebookNode) -> None:
    meta = nb.get("metadata") or {}
    if not isinstance(meta, dict):
        return
    lang_info = meta.get("language_info") or {}
    if isinstance(lang_info, dict):
        lang_name = str(lang_info.get("name", "")).strip().lower()
        if lang_name and lang_name not in _PYTHON_LANG_NAMES:
            raise NotebookParseError(
                "UNSUPPORTED_NOTEBOOK",
                f"Only Python notebooks are supported (found language '{lang_name}').",
            )
    kernelspec = meta.get("kernelspec") or {}
    if isinstance(kernelspec, dict):
        ks_lang = str(kernelspec.get("language", "")).strip().lower()
        if ks_lang and ks_lang not in _PYTHON_LANG_NAMES:
            raise NotebookParseError(
                "UNSUPPORTED_NOTEBOOK",
                f"Only Python kernels are supported (found kernel language '{ks_lang}').",
            )
        ks_name = str(kernelspec.get("name", "")).strip().lower()
        if ks_name and not any(ks_name.startswith(p) for p in _PYTHON_KERNEL_PREFIXES):
            if ks_name in {"ir", "r", "julia", "scala", "bash", "sh", "zsh", "rust", "go"}:
                raise NotebookParseError(
                    "UNSUPPORTED_NOTEBOOK",
                    f"Unsupported non-Python kernel '{ks_name}'.",
                )


def parse_notebook_bytes(
    raw_bytes: bytes,
    *,
    max_notebook_bytes: int = 5 * 1024 * 1024,
    max_cells: int = 200,
) -> ParsedNotebook:
    """Validate and parse raw .ipynb bytes into canonical Cell DTOs without code execution."""
    if not raw_bytes:
        raise NotebookParseError("INVALID_NOTEBOOK", "Notebook file is empty.")
    if len(raw_bytes) > max_notebook_bytes:
        raise NotebookParseError(
            "UPLOAD_TOO_LARGE",
            f"Notebook exceeds maximum size of {max_notebook_bytes} bytes.",
        )

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NotebookParseError(
            "INVALID_NOTEBOOK", "Notebook must be valid UTF-8 JSON."
        ) from exc

    try:
        raw_json = json.loads(text)
    except json.JSONDecodeError as exc:
        raise NotebookParseError(
            "INVALID_NOTEBOOK", f"Notebook is not valid JSON: {exc.msg}"
        ) from exc

    if not isinstance(raw_json, dict) or "cells" not in raw_json:
        raise NotebookParseError(
            "INVALID_NOTEBOOK", "Notebook JSON must be an object with a 'cells' array."
        )

    nb_ver = raw_json.get("nbformat")
    if nb_ver != 4:
        raise NotebookParseError(
            "UNSUPPORTED_NOTEBOOK",
            f"Only nbformat v4 notebooks are supported (found nbformat={nb_ver!r}).",
        )

    try:
        nb = nbformat.reads(text, as_version=nbformat.NO_CONVERT)
        nbformat.validate(nb)
    except Exception as exc:
        raise NotebookParseError(
            "INVALID_NOTEBOOK", f"Invalid nbformat v4 notebook: {exc}"
        ) from exc

    _validate_python_kernel(nb)

    if len(nb.cells) > max_cells:
        raise NotebookParseError(
            "UNSUPPORTED_NOTEBOOK",
            f"Notebook has {len(nb.cells)} cells, exceeding limit of {max_cells}.",
        )

    seen_ids: set[str] = set()
    cells: list[Cell] = []
    code_count = 0
    markdown_count = 0
    raw_count = 0

    for idx, raw_cell in enumerate(nb.cells):
        ctype = str(raw_cell.get("cell_type", ""))
        if ctype not in ("code", "markdown", "raw"):
            raise NotebookParseError(
                "UNSUPPORTED_NOTEBOOK", f"Unsupported cell_type '{ctype}' at index {idx}."
            )
        cell_type: CellType = ctype  # type: ignore[assignment]

        candidate_id = raw_cell.get("id")
        if (
            isinstance(candidate_id, str)
            and _SAFE_CELL_ID_RE.match(candidate_id)
            and candidate_id not in seen_ids
        ):
            cell_id = candidate_id
        else:
            cell_id = str(uuid.uuid4())
        seen_ids.add(cell_id)

        source_raw = raw_cell.get("source", "")
        if isinstance(source_raw, list):
            source_str = "".join(str(x) for x in source_raw)
        elif isinstance(source_raw, str):
            source_str = source_raw
        else:
            source_str = str(source_raw)
        source_norm = normalize_source(source_str)

        if cell_type == "code":
            code_count += 1
            exec_count = raw_cell.get("execution_count")
            if not isinstance(exec_count, int) or isinstance(exec_count, bool):
                exec_count = None
            saved_outputs = _sanitize_saved_outputs(raw_cell.get("outputs"))
        else:
            exec_count = None
            saved_outputs = []
            if cell_type == "markdown":
                markdown_count += 1
            else:
                raw_count += 1

        cells.append(
            Cell(
                cell_id=cell_id,
                cell_index=idx,
                cell_type=cell_type,
                source=source_norm,
                execution_count=exec_count,
                saved_outputs=saved_outputs,
            )
        )

    return ParsedNotebook(
        cells=cells,
        total_cells=len(cells),
        code_cells=code_count,
        markdown_cells=markdown_count,
        raw_cells=raw_count,
    )


def parse_notebook(path: Path) -> list[Cell]:
    """Parse an .ipynb file into canonical Cell DTOs without executing code."""
    raw_bytes = Path(path).read_bytes()
    return parse_notebook_bytes(raw_bytes).cells
