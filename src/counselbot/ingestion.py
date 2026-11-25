"""Docling + HybridChunker ingestion into a private JSONL artifact."""

from __future__ import annotations

import argparse
import json
import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .manifest import ManifestEntry, ManifestError, load_manifest
from .security import Collection, Matter, Role


class IngestionError(RuntimeError):
    """Raised when ingestion cannot safely complete."""


class ChunkRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str = Field(min_length=1)
    source_document: str = Field(min_length=1)
    collection: Collection
    access_roles: tuple[Role, ...] = Field(min_length=1)
    matter_id: Matter
    section_title: str = Field(min_length=1)
    chunk_type: Literal["text", "table", "heading", "code"]
    doc_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    page: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def section_context_is_embedded(self) -> "ChunkRecord":
        if not self.text.startswith(self.section_title):
            raise ValueError("embedded text must start with section_title context")
        return self


class IngestionReport(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    document_count: int
    chunk_count: int
    failed_documents: tuple[str, ...]
    chunks: tuple[ChunkRecord, ...]


def _page_number(chunk: object) -> int | None:
    pages: list[int] = []
    for item in getattr(getattr(chunk, "meta", None), "doc_items", ()):
        for prov in getattr(item, "prov", ()):
            page_no = getattr(prov, "page_no", None)
            if isinstance(page_no, int):
                pages.append(page_no)
    return min(pages) if pages else None


def _chunk_type(chunk: object) -> Literal["text", "table", "heading", "code"]:
    labels = {str(getattr(item, "label", "")).lower() for item in getattr(chunk.meta, "doc_items", ())}
    if any("table" in label for label in labels):
        return "table"
    if labels and all("section_header" in label or "title" in label for label in labels):
        return "heading"
    if any("code" in label for label in labels):
        return "code"
    return "text"


def _record(entry: ManifestEntry, ordinal: int, text: str, section: str, kind: str, page: int | None) -> ChunkRecord:
    clean_section = section.strip() or Path(entry.source_document).stem.replace("_", " ")
    body = text.strip()
    contextual = body if body.startswith(clean_section) else f"{clean_section}\n{body}"
    return ChunkRecord.model_validate(
        {
            "text": contextual,
            "source_document": entry.source_document,
            "collection": entry.collection,
            "access_roles": entry.access_roles,
            "matter_id": entry.matter_id,
            "section_title": clean_section,
            "chunk_type": kind,
            "doc_id": entry.doc_id,
            "chunk_id": f"{entry.doc_id}:{ordinal:04d}",
            "page": page,
        }
    )


def _markdown_fenced_chunks(entry: ManifestEntry, start: int) -> list[ChunkRecord]:
    """Preserve literal fences after Docling has structurally processed the Markdown."""

    source = entry.resolved_path.read_text(encoding="utf-8")
    heading = Path(entry.source_document).stem.replace("_", " ")
    records: list[ChunkRecord] = []
    ordinal = start
    lines = source.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("#"):
            heading = line.lstrip("#").strip() or heading
        if line.lstrip().startswith("```"):
            fence = [line]
            i += 1
            while i < len(lines):
                fence.append(lines[i])
                if lines[i].lstrip().startswith("```"):
                    break
                i += 1
            records.append(_record(entry, ordinal, "\n".join(fence), heading, "code", None))
            ordinal += 1
        i += 1
    return records


def _docling_chunks(entry: ManifestEntry) -> list[ChunkRecord]:
    from docling.chunking import HybridChunker
    from docling.document_converter import DocumentConverter

    conversion = DocumentConverter().convert(entry.resolved_path)
    chunker = HybridChunker()
    records: list[ChunkRecord] = []
    for ordinal, chunk in enumerate(chunker.chunk(conversion.document), start=1):
        headings = list(getattr(chunk.meta, "headings", None) or ())
        section = headings[-1] if headings else conversion.document.name.replace("_", " ")
        text = chunker.contextualize(chunk)
        records.append(_record(entry, ordinal, text, section, _chunk_type(chunk), _page_number(chunk)))
    if entry.format == "md":
        records.extend(_markdown_fenced_chunks(entry, len(records) + 1))
    return records


def _write_private_jsonl(output: Path, chunks: Iterable[ChunkRecord]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        for chunk in chunks:
            handle.write(json.dumps(chunk.model_dump(mode="json"), ensure_ascii=False) + "\n")
    os.chmod(output, 0o600)


def ingest_dataset(dataset_root: Path, manifest_path: Path, output: Path) -> IngestionReport:
    """Validate the complete manifest, then process every listed document locally."""

    try:
        entries = load_manifest(manifest_path, dataset_root)
    except ManifestError as exc:
        raise IngestionError(str(exc)) from exc

    chunks: list[ChunkRecord] = []
    failures: list[str] = []
    for entry in entries:
        try:
            document_chunks = _docling_chunks(entry)
            if not document_chunks:
                raise IngestionError("document produced no chunks")
            chunks.extend(document_chunks)
        except Exception as exc:  # report exact document and fail the overall run
            failures.append(f"{entry.source_document}: {type(exc).__name__}: {exc}")

    if failures:
        raise IngestionError("; ".join(failures))
    _write_private_jsonl(output, chunks)
    return IngestionReport(
        document_count=len(entries),
        chunk_count=len(chunks),
        failed_documents=(),
        chunks=tuple(chunks),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest CounselBot documents locally with Docling")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = ingest_dataset(args.dataset, args.dataset / "manifest.json", args.output)
    print(json.dumps({"documents": report.document_count, "chunks": report.chunk_count, "output": str(args.output)}))


if __name__ == "__main__":
    main()
