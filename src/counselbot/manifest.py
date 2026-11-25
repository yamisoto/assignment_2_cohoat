"""Strict manifest loading with containment and file-integrity checks."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .security import Collection, Matter, Role


class ManifestError(ValueError):
    """Raised when the manifest cannot be trusted for indexing."""


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    source_document: str = Field(min_length=1)
    doc_id: str = Field(min_length=1, pattern=r"^[A-Z0-9-]+$")
    path: str = Field(min_length=1)
    collection: Collection
    access_roles: tuple[Role, ...] = Field(min_length=1)
    matter_id: Matter
    format: Literal["pdf", "md"]
    resolved_path: Path


def _safe_resolve(dataset_root: Path, relative: str) -> Path:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts or "\\" in relative:
        raise ManifestError(f"unsafe manifest path: {relative}")
    root = dataset_root.resolve(strict=True)
    candidate = (root / Path(*pure.parts)).resolve(strict=False)
    if not candidate.is_relative_to(root):
        raise ManifestError(f"path escapes dataset root: {relative}")
    return candidate


def load_manifest(manifest_path: Path, dataset_root: Path) -> tuple[ManifestEntry, ...]:
    """Load and fully validate the manifest before any document is processed."""

    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"cannot read manifest: {exc}") from exc
    if not isinstance(raw, list) or not raw:
        raise ManifestError("manifest must be a non-empty JSON array")

    entries: list[ManifestEntry] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ManifestError(f"entry {index} must be an object")
        try:
            path_value = item.get("path")
            if not isinstance(path_value, str):
                raise ManifestError(f"entry {index} path must be a string")
            resolved = _safe_resolve(dataset_root, path_value)
            roles = item.get("access_roles")
            if not isinstance(roles, list):
                raise ManifestError(f"entry {index} access_roles must be an array")
            entry = ManifestEntry.model_validate(
                {**item, "access_roles": tuple(roles), "resolved_path": resolved}
            )
        except (ValidationError, ManifestError) as exc:
            raise ManifestError(f"invalid entry {index}: {exc}") from exc

        if entry.doc_id in seen:
            raise ManifestError(f"duplicate doc_id: {entry.doc_id}")
        seen.add(entry.doc_id)
        if Path(entry.path).name != entry.source_document:
            raise ManifestError(f"source_document mismatch for {entry.doc_id}")
        expected_suffix = ".md" if entry.format == "md" else ".pdf"
        if entry.resolved_path.suffix.lower() != expected_suffix:
            raise ManifestError(f"format mismatch for {entry.doc_id}")
        if not entry.resolved_path.is_file():
            raise ManifestError(f"missing file: {entry.path}")
        entries.append(entry)

    return tuple(entries)
