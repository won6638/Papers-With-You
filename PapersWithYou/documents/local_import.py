
"""Safely import a local PDF into the managed document library."""

from hashlib import sha256
from pathlib import Path
import os
import shutil

from ..model import atomic_json
from ..service import validate_pdf
from .importer import _reuse_existing
from .legacy_batch import find_unfinished_imports
from .model import Document
from .repository import (
    DocumentRepository,
    DuplicateDocumentError,
)


MAX_PDF_BYTES = 50 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024


def import_local_pdf(repo, pdf_path):
    """Copy and register a local PDF without changing the source."""

    if not isinstance(repo, DocumentRepository):
        raise TypeError(
            "repo must be a DocumentRepository"
        )

    source = Path(pdf_path).expanduser().resolve(
        strict=True
    )

    if not source.is_file():
        raise ValueError("Source must be a regular file")

    if source.suffix.lower() != ".pdf":
        raise ValueError("Only .pdf files are supported")

    initial_size = source.stat().st_size

    if initial_size > MAX_PDF_BYTES:
        raise ValueError("PDF exceeds the 50 MiB limit")

    # Reuse the existing structural PDF validation.
    file_hash, size_bytes, pages = validate_pdf(source)

    if size_bytes > MAX_PDF_BYTES:
        raise ValueError("PDF exceeds the 50 MiB limit")

    # Protect previous interrupted import work.
    unfinished = find_unfinished_imports(repo)

    if unfinished:
        raise RuntimeError(
            "Unfinished document import folders found. "
            "Review them before importing: "
            + ", ".join(unfinished)
        )

    # Reuse a document with identical file contents.
    existing = _reuse_existing(repo, file_hash)

    if existing is not None:
        return existing

    # No explicit title: Document.new uses the filename
    # and records its provenance as "filename".
    document = Document.new(
        original_name=source.name,
        sha256=file_hash,
        size_bytes=size_bytes,
        document_type="unclassified",
        source_kind="local_import",
    )

    documents_root = repo.root / "documents"
    documents_root.mkdir(parents=True, exist_ok=True)

    staging = (
        documents_root / f".import-{document.document_id}"
    )
    final_dir = (
        documents_root / document.document_id
    )

    filename = Path(
        document.file.stored_path
    ).name

    staging_created = False
    final_created = False

    try:
        # Work in a private staging directory.
        staging.mkdir(exist_ok=False)
        staging_created = True

        target = staging / filename

        copied_hash = sha256()
        copied_size = 0

        # Copy while calculating the destination hash.
        with (
            source.open("rb") as reader,
            target.open("xb") as writer,
        ):
            while True:
                block = reader.read(CHUNK_SIZE)

                if not block:
                    break

                copied_size += len(block)

                if copied_size > MAX_PDF_BYTES:
                    raise ValueError(
                        "PDF exceeded the size limit"
                    )

                writer.write(block)
                copied_hash.update(block)

            writer.flush()
            os.fsync(writer.fileno())

        # Detect changes during copying.
        if (
            copied_hash.hexdigest() != file_hash
            or copied_size != size_bytes
        ):
            raise ValueError(
                "Source PDF changed during copying"
            )

        # Do not save the user's absolute source path.
        atomic_json(
            staging / "source_metadata.json",
            {
                "schema_version": 1,
                "source_kind": "local_import",
                "source_file": {
                    "name": source.name,
                    "sha256": file_hash,
                    "size_bytes": size_bytes,
                    "pages": pages,
                },
            },
        )

        # Move the completed folder into its final place.
        staging.rename(final_dir)
        staging_created = False
        final_created = True

        # Register only after the file copy succeeds.
        repo.add(document)

        return {
            "status": "imported",
            "document_id": document.document_id,
            "stored_path": str(
                repo.root / document.file.stored_path
            ),
        }

    except BaseException as error:
        # Remove only files created by this failed operation.
        if final_created:
            shutil.rmtree(final_dir)

        if staging_created:
            shutil.rmtree(staging)

        # Another operation might have registered the
        # identical SHA-256 before this INSERT.
        if isinstance(error, DuplicateDocumentError):
            existing = _reuse_existing(
                repo, file_hash
            )

            if existing is not None:
                return existing

        raise
