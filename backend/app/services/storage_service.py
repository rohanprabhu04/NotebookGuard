"""Safe filesystem artifact storage with path containment and atomic writes (Owner: Member 2)."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

ALLOWED_RESOURCE_EXTENSIONS = frozenset(
    {".csv", ".tsv", ".json", ".txt", ".parquet", ".npy"}
)

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class StorageError(Exception):
    """Raised when a storage validation or containment check fails."""


def compute_sha256(data: bytes) -> str:
    """Return hex SHA-256 digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def normalize_source(source: str) -> str:
    """Normalize line endings to LF so source hashes are platform-independent."""
    return source.replace("\r\n", "\n").replace("\r", "\n")


def compute_source_sha256(source: str) -> str:
    """Return hex SHA-256 digest of UTF-8 normalized cell source."""
    return hashlib.sha256(normalize_source(source).encode("utf-8")).hexdigest()


def sanitize_notebook_filename(filename: str) -> str:
    """Sanitize a display notebook filename without allowing path traversal."""
    if not filename or "\x00" in filename:
        raise StorageError("Invalid notebook filename.")
    # Reject explicit traversal or directory components
    normalized = filename.replace("\\", "/")
    if "/" in normalized or ".." in normalized:
        basename = normalized.split("/")[-1]
        if not basename or basename in {".", ".."} or ".." in normalized:
            raise StorageError("Notebook filename must not contain path traversal.")
    else:
        basename = normalized

    if not basename.lower().endswith(".ipynb"):
        raise StorageError("Uploaded notebook must have a .ipynb extension.")

    cleaned = _SAFE_FILENAME_RE.sub("_", basename).strip("._")
    if not cleaned or not cleaned.lower().endswith(".ipynb"):
        cleaned = "experiment.ipynb"
    return cleaned


def sanitize_resource_relative_path(filename: str) -> str:
    """Validate and map an uploaded supporting filename to canonical staged path.

    - ``requirements.txt`` maps to ``requirements.txt`` at workspace root.
    - Allowed data files (``.csv``, ``.tsv``, ``.json``, ``.txt``, ``.parquet``, ``.npy``)
      map to ``data/<sanitized_basename>``.
    """
    if not filename or "\x00" in filename:
        raise StorageError("Invalid supporting file name.")

    normalized = filename.replace("\\", "/")
    if (
        normalized.startswith("/")
        or ".." in normalized.split("/")
        or ":" in normalized.split("/")[0]
    ):
        raise StorageError(f"Path traversal or absolute path rejected: {filename}")

    basename = normalized.split("/")[-1]
    if not basename or basename in {".", ".."}:
        raise StorageError(f"Invalid supporting file basename: {filename}")

    if basename == "requirements.txt":
        return "requirements.txt"

    ext = Path(basename).suffix.lower()
    if ext not in ALLOWED_RESOURCE_EXTENSIONS:
        raise StorageError(
            f"Unsupported resource file type '{ext}'. Allowed: "
            + ", ".join(sorted(ALLOWED_RESOURCE_EXTENSIONS))
            + ", or requirements.txt."
        )

    stem = Path(basename).stem
    safe_stem = _SAFE_FILENAME_RE.sub("_", stem).strip("._") or "resource"
    safe_name = f"{safe_stem}{ext}"
    if safe_name == "requirements.txt":
        return "requirements.txt"
    return f"data/{safe_name}"


class StorageService:
    """Manages immutable and generated artifacts strictly under STORAGE_ROOT."""

    def __init__(self, storage_root: Path) -> None:
        self.root = Path(storage_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _assert_no_symlinks_in_relative(self, relative_key: str) -> Path:
        if not relative_key or "\x00" in relative_key:
            raise StorageError("Invalid storage key.")
        norm = relative_key.replace("\\", "/")
        if norm.startswith("/") or ":" in norm:
            raise StorageError("Storage key must be relative.")
        parts = [p for p in norm.split("/") if p]
        if any(p in {".", ".."} for p in parts):
            raise StorageError("Path traversal rejected in storage key.")

        curr = self.root
        for part in parts:
            curr = curr / part
            if curr.exists() and curr.is_symlink():
                raise StorageError(f"Symlink rejected at storage path: {relative_key}")

        resolved = curr.resolve()
        if not resolved.is_relative_to(self.root):
            raise StorageError("Resolved path escapes storage root.")
        return resolved

    def resolve_key(self, relative_key: str) -> Path:
        """Resolve a relative storage key safely within STORAGE_ROOT."""
        return self._assert_no_symlinks_in_relative(relative_key)

    def read_bytes(self, relative_key: str) -> bytes:
        path = self.resolve_key(relative_key)
        if not path.is_file():
            raise FileNotFoundError(f"Artifact not found: {relative_key}")
        return path.read_bytes()

    def write_bytes_atomic(
        self, relative_key: str, data: bytes, *, overwrite: bool = False
    ) -> Path:
        target = self.resolve_key(relative_key)
        if target.exists() and not overwrite:
            raise StorageError(f"Refusing to overwrite immutable artifact: {relative_key}")

        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-check parent symlinks after mkdir
        self._assert_no_symlinks_in_relative(relative_key)

        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(target.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise
        return target

    def copy_from_external_atomic(
        self, relative_key: str, src_path: Path, *, max_bytes: int | None = None
    ) -> Path:
        """Copy an external artifact (e.g. from sandbox output) after checking no symlinks."""
        src = Path(src_path)
        if src.is_symlink():
            raise StorageError("Refusing to read symlink artifact.")
        if not src.is_file():
            raise FileNotFoundError(f"Source artifact not found: {src_path}")
        data = src.read_bytes()
        if max_bytes is not None and len(data) > max_bytes:
            raise StorageError("Artifact exceeds maximum allowed size.")
        return self.write_bytes_atomic(relative_key, data, overwrite=True)

    def delete_key(self, relative_key: str) -> None:
        try:
            target = self.resolve_key(relative_key)
        except StorageError:
            return
        if target.exists() and target.is_file():
            target.unlink(missing_ok=True)

    # Canonical storage key builders (BACKEND.md Section 8.4)
    @staticmethod
    def original_notebook_key(notebook_id: str) -> str:
        return f"{notebook_id}/original/experiment.ipynb"

    @staticmethod
    def resource_key(notebook_id: str, file_id: str) -> str:
        return f"{notebook_id}/resources/{file_id}"

    @staticmethod
    def version_notebook_key(notebook_id: str, version_id: str) -> str:
        return f"{notebook_id}/versions/{version_id}.ipynb"

    @staticmethod
    def execution_notebook_key(notebook_id: str, execution_id: str) -> str:
        return f"{notebook_id}/executions/{execution_id}/executed.ipynb"

    @staticmethod
    def execution_logs_key(notebook_id: str, execution_id: str) -> str:
        return f"{notebook_id}/executions/{execution_id}/logs.json"

    @staticmethod
    def report_html_key(notebook_id: str, analysis_id: str, execution_id: str) -> str:
        return f"{notebook_id}/reports/{analysis_id}/{execution_id}/report.html"

    @staticmethod
    def report_package_key(notebook_id: str, analysis_id: str, execution_id: str) -> str:
        return f"{notebook_id}/reports/{analysis_id}/{execution_id}/package.zip"
