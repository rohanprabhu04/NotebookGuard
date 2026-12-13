"""Notebook upload, validation, and version management service (Owner: Member 2)."""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.database.models import utc_now_iso
from app.database.repository import Repository, new_uuid
from app.engines.parser import NotebookParseError, parse_notebook_bytes
from app.schemas.dtos import Cell, Notebook
from app.services.storage_service import (
    StorageError,
    StorageService,
    compute_sha256,
    sanitize_notebook_filename,
    sanitize_resource_relative_path,
)


class ServiceValidationError(Exception):
    """Raised when request validation fails (maps to 400 or 413)."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class NotebookService:
    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        storage: StorageService,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.storage = storage

    def upload_notebook(
        self,
        notebook_filename: str,
        notebook_bytes: bytes,
        supporting_files: list[tuple[str, bytes]],
    ) -> Notebook:
        max_upload_bytes = self.settings.max_upload_mb * 1024 * 1024
        max_notebook_bytes = self.settings.max_notebook_mb * 1024 * 1024

        total_bytes = len(notebook_bytes) + sum(len(data) for _, data in supporting_files)
        if total_bytes > max_upload_bytes:
            raise ServiceValidationError(
                "UPLOAD_TOO_LARGE",
                f"Total upload size ({total_bytes} bytes) exceeds limit of {max_upload_bytes} bytes.",
                status_code=413,
            )
        if len(notebook_bytes) > max_notebook_bytes:
            raise ServiceValidationError(
                "UPLOAD_TOO_LARGE",
                f"Notebook size ({len(notebook_bytes)} bytes) exceeds limit of {max_notebook_bytes} bytes.",
                status_code=413,
            )

        try:
            safe_filename = sanitize_notebook_filename(notebook_filename)
        except StorageError as exc:
            raise ServiceValidationError("INVALID_NOTEBOOK", str(exc), status_code=400) from exc

        try:
            parsed = parse_notebook_bytes(
                notebook_bytes,
                max_notebook_bytes=max_notebook_bytes,
                max_cells=self.settings.max_cells,
            )
        except NotebookParseError as exc:
            status = 413 if exc.code == "UPLOAD_TOO_LARGE" else 400
            raise ServiceValidationError(exc.code, exc.message, status_code=status) from exc

        seen_rel_paths: set[str] = set()
        staged_files: list[tuple[str, str, bytes, str]] = []  # (file_id, rel_path, data, sha256)
        for raw_name, raw_data in supporting_files:
            try:
                rel_path = sanitize_resource_relative_path(raw_name)
            except StorageError as exc:
                raise ServiceValidationError("INVALID_REQUEST", str(exc), status_code=400) from exc
            if rel_path in seen_rel_paths:
                raise ServiceValidationError(
                    "INVALID_REQUEST",
                    f"Duplicate supporting file path '{rel_path}'.",
                    status_code=400,
                )
            seen_rel_paths.add(rel_path)
            staged_files.append(
                (new_uuid(), rel_path, raw_data, compute_sha256(raw_data))
            )

        notebook_id = new_uuid()
        version_id = new_uuid()
        now = utc_now_iso()
        notebook_sha = compute_sha256(notebook_bytes)

        written_keys: list[str] = []
        try:
            orig_key = self.storage.original_notebook_key(notebook_id)
            self.storage.write_bytes_atomic(orig_key, notebook_bytes, overwrite=False)
            written_keys.append(orig_key)

            ver_key = self.storage.version_notebook_key(notebook_id, version_id)
            self.storage.write_bytes_atomic(ver_key, notebook_bytes, overwrite=False)
            written_keys.append(ver_key)

            file_records: list[dict[str, Any]] = []
            for file_id, rel_path, raw_data, fsha in staged_files:
                fkey = self.storage.resource_key(notebook_id, file_id)
                self.storage.write_bytes_atomic(fkey, raw_data, overwrite=False)
                written_keys.append(fkey)
                file_records.append(
                    {
                        "file_id": file_id,
                        "relative_path": rel_path,
                        "storage_key": fkey,
                        "size_bytes": len(raw_data),
                        "sha256": fsha,
                    }
                )

            return self.repo.create_notebook(
                metadata={
                    "notebook_id": notebook_id,
                    "filename": safe_filename,
                    "total_cells": parsed.total_cells,
                    "code_cells": parsed.code_cells,
                    "markdown_cells": parsed.markdown_cells,
                    "created_at": now,
                },
                original_version={
                    "version_id": version_id,
                    "storage_key": ver_key,
                    "sha256": notebook_sha,
                    "cells": parsed.cells,
                    "created_at": now,
                },
                files=file_records,
            )
        except Exception:
            for key in written_keys:
                self.storage.delete_key(key)
            raise

    def list_notebooks(self) -> list[Notebook]:
        return self.repo.list_notebooks()

    def get_notebook(self, notebook_id: str) -> Notebook:
        return self.repo.get_notebook(notebook_id)

    def get_cells(self, notebook_id: str, version_id: str) -> list[Cell]:
        self.repo.get_notebook(notebook_id)
        return self.repo.get_cells(version_id, notebook_id=notebook_id)

    def get_history(self, notebook_id: str) -> dict[str, list[Any]]:
        return self.repo.get_history(notebook_id)

    def get_notebook_bytes(self, notebook_id: str, version_id: str) -> tuple[bytes, str]:
        nb = self.repo.get_notebook(notebook_id)
        _, storage_key, _ = self.repo.get_version_details(version_id, notebook_id=notebook_id)
        data = self.storage.read_bytes(storage_key)
        return data, nb.filename
