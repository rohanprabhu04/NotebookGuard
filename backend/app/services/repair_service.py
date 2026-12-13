"""Repair review and atomic version application service (Owner: Member 2)."""

from __future__ import annotations

from app.database.models import utc_now_iso
from app.database.repository import ConflictError, Repository, new_uuid
from app.engines.repair_engine import RepairValidationError, apply_operations_to_cells
from app.schemas.dtos import (
    ApplyRepairsRequest,
    Repair,
    ReviewRepairRequest,
    Version,
)
from app.services.storage_service import StorageService, compute_source_sha256


class RepairService:
    def __init__(self, repo: Repository, storage: StorageService) -> None:
        self.repo = repo
        self.storage = storage

    def review_repair(self, repair_id: str, req: ReviewRepairRequest) -> Repair:
        if req.decision in ("accepted", "rejected") and req.operations is not None:
            raise ConflictError(
                "INVALID_REQUEST",
                f"Decision '{req.decision}' must omit operations.",
            )
        if req.decision == "edited":
            if not req.operations:
                raise ConflictError(
                    "INVALID_REQUEST",
                    "Edited decision requires a non-empty operations list.",
                )
            existing = self.repo.get_repair(repair_id)
            cells = self.repo.get_cells(existing.version_id)
            cell_map = {c.cell_id: c for c in cells}
            for op in req.operations:
                target = cell_map.get(op.cell_id)
                if target is None:
                    raise ConflictError(
                        "INVALID_REQUEST",
                        f"Edited operation targets unknown cell '{op.cell_id}'.",
                    )
                actual_sha = compute_source_sha256(target.source)
                if op.expected_source_sha256 != actual_sha:
                    raise ConflictError(
                        "STALE_VERSION",
                        f"Edited operation expected_source_sha256 does not match cell '{op.cell_id}'.",
                    )

        return self.repo.review_repair(repair_id, req.decision, req.operations)

    def apply_repairs(self, notebook_id: str, req: ApplyRepairsRequest) -> Version:
        nb = self.repo.get_notebook(notebook_id)
        if nb.current_version_id != req.version_id:
            raise ConflictError(
                "STALE_VERSION",
                f"Version '{req.version_id}' is stale; current version is '{nb.current_version_id}'.",
            )

        version, storage_key, cells = self.repo.get_version_details(
            req.version_id, notebook_id=notebook_id
        )
        repairs = self.repo.get_repairs_by_ids(req.repair_ids)
        raw_bytes = self.storage.read_bytes(storage_key)

        try:
            applied = apply_operations_to_cells(
                version, cells, repairs, original_raw_bytes=raw_bytes
            )
        except RepairValidationError as exc:
            raise ConflictError(exc.code, exc.message) from exc

        new_version_id = new_uuid()
        new_key = self.storage.version_notebook_key(notebook_id, new_version_id)
        self.storage.write_bytes_atomic(new_key, applied.notebook_bytes, overwrite=False)
        try:
            return self.repo.commit_repaired_version(
                parent_id=req.version_id,
                version={
                    "version_id": new_version_id,
                    "storage_key": new_key,
                    "sha256": applied.notebook_sha256,
                    "cells": applied.cells,
                    "created_at": utc_now_iso(),
                },
                repair_ids=req.repair_ids,
                notebook_id=notebook_id,
            )
        except Exception:
            self.storage.delete_key(new_key)
            raise
