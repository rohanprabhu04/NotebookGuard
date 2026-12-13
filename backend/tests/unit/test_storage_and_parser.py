"""Unit tests for storage containment, resource sanitization, and nbformat v4 parser."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from app.engines.parser import NotebookParseError, parse_notebook_bytes
from app.services.storage_service import (
    StorageError,
    StorageService,
    compute_sha256,
    compute_source_sha256,
    sanitize_notebook_filename,
    sanitize_resource_relative_path,
)
from tests.conftest import make_ipynb_bytes


def test_parse_valid_notebook_sanitizes_outputs_and_preserves_counts():
    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
    raw = make_ipynb_bytes(
        [
            ("markdown", "# Experiment\nTitle", None),
            (
                "code",
                "import pandas as pd\r\nx = 1\r\n",
                {
                    "id": "cell-1",
                    "execution_count": 3,
                    "outputs": [
                        {"output_type": "stream", "name": "stdout", "text": "ok\n"},
                        {
                            "output_type": "display_data",
                            "data": {
                                "text/html": "<script>alert(1)</script>",
                                "image/svg+xml": "<svg></svg>",
                                "text/plain": "<Figure>",
                                "image/png": png_b64,
                            },
                            "metadata": {},
                        },
                    ],
                },
            ),
            ("code", "y = x + 1", {"id": "cell-2", "execution_count": None, "outputs": []}),
        ]
    )
    parsed = parse_notebook_bytes(raw)
    assert parsed.total_cells == 3
    assert parsed.code_cells == 2
    assert parsed.markdown_cells == 1
    assert parsed.cells[0].cell_type == "markdown"
    assert parsed.cells[0].execution_count is None
    assert parsed.cells[1].cell_id == "cell-1"
    assert parsed.cells[1].execution_count == 3
    assert parsed.cells[1].source == "import pandas as pd\nx = 1\n"
    assert len(parsed.cells[1].saved_outputs) == 2
    disp = parsed.cells[1].saved_outputs[1]["data"]
    assert "text/html" not in disp
    assert "image/svg+xml" not in disp
    assert disp["text/plain"] == "<Figure>"
    assert disp["image/png"] == png_b64


def test_parse_rejects_malformed_non_v4_non_python_and_oversized():
    with pytest.raises(NotebookParseError) as exc1:
        parse_notebook_bytes(b"{not json")
    assert exc1.value.code == "INVALID_NOTEBOOK"

    v3_bytes = make_ipynb_bytes([("code", "x = 1", None)], nbformat_version=3)
    with pytest.raises(NotebookParseError) as exc2:
        parse_notebook_bytes(v3_bytes)
    assert exc2.value.code == "UNSUPPORTED_NOTEBOOK"

    r_bytes = make_ipynb_bytes([("code", "x <- 1", None)], language="R")
    with pytest.raises(NotebookParseError) as exc3:
        parse_notebook_bytes(r_bytes)
    assert exc3.value.code == "UNSUPPORTED_NOTEBOOK"

    many_cells = make_ipynb_bytes([("code", "x = 1", None)] * 6)
    with pytest.raises(NotebookParseError) as exc4:
        parse_notebook_bytes(many_cells, max_cells=5)
    assert exc4.value.code == "UNSUPPORTED_NOTEBOOK"


def test_parse_deduplicates_duplicate_cell_ids():
    raw = make_ipynb_bytes(
        [
            ("code", "a = 1", {"id": "dup"}),
            ("code", "b = 2", {"id": "dup"}),
        ]
    )
    parsed = parse_notebook_bytes(raw)
    assert parsed.cells[0].cell_id == "dup"
    assert parsed.cells[1].cell_id != "dup"


def test_resource_path_sanitization_and_storage_containment(tmp_path: Path):
    assert sanitize_resource_relative_path("requirements.txt") == "requirements.txt"
    assert sanitize_resource_relative_path("data.csv") == "data/data.csv"
    assert sanitize_resource_relative_path("my dataset (1).parquet") == "data/my_dataset_1.parquet"
    assert sanitize_notebook_filename("exp.ipynb") == "exp.ipynb"

    for bad in ["../secret.csv", "/etc/passwd.csv", "C:\\Windows\\a.csv", "model.pkl", "run.py"]:
        with pytest.raises(StorageError):
            sanitize_resource_relative_path(bad)

    with pytest.raises(StorageError):
        sanitize_notebook_filename("../evil.ipynb")
    with pytest.raises(StorageError):
        sanitize_notebook_filename("script.py")

    storage = StorageService(tmp_path / "store")
    with pytest.raises(StorageError):
        storage.resolve_key("../escape.txt")

    key = storage.original_notebook_key("nb1")
    storage.write_bytes_atomic(key, b"immutable", overwrite=False)
    assert storage.read_bytes(key) == b"immutable"
    with pytest.raises(StorageError):
        storage.write_bytes_atomic(key, b"overwrite", overwrite=False)

    assert compute_source_sha256("a = 1\r\nb = 2") == compute_source_sha256("a = 1\nb = 2")
    assert compute_sha256(b"abc") == compute_sha256(b"abc")
