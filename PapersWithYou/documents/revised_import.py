"""Import a revised PDF as a new version without modifying the parent."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import os
import shutil

from ..model import atomic_json
from ..service import validate_pdf
from .importer import _hash_file
from .legacy_batch import find_unfinished_imports
from .local_import import CHUNK_SIZE, MAX_PDF_BYTES
from .model import Document
from .repository import DocumentRepository, DuplicateDocumentError


def import_revised_pdf(
    repo,
    parent_document_id,
    pdf_path,
    *,
    change_note,
):
    """Safely add a new PDF version to the parent's document family."""
    if not isinstance(repo, DocumentRepository):
        raise TypeError("repo must be a DocumentRepository")

    if not isinstance(parent_document_id, str) or not parent_document_id:
        raise ValueError("Invalid parent_document_id")

    if (
        not isinstance(change_note, str)
        or not change_note.strip()
        or len(change_note) > 1000
    ):
        raise ValueError("change_note must contain 1..1000 characters")
    change_note = change_note.strip()

    parent = repo.get(parent_document_id)
    if parent is None:
        raise KeyError(f"No active parent document: {parent_document_id}")

    history = repo.list_document_versions(parent_document_id)
    if history[-1]["document_id"] != parent_document_id:
        raise ValueError("Only the latest version can be revised")

    # Verify the registered parent before deriving a new version from it.
    parent_path = repo.root / parent.file.stored_path
    if (
        not parent_path.is_file()
        or _hash_file(parent_path) != parent.file.sha256
    ):
        raise RuntimeError("Original document file is missing or modified")

    source = Path(pdf_path).expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".pdf":
        raise ValueError("Source must be a PDF file")
    if source.stat().st_size > MAX_PDF_BYTES:
        raise ValueError("PDF exceeds the 50 MiB limit")

    file_hash, size_bytes, pages = validate_pdf(source)
    if size_bytes > MAX_PDF_BYTES:
        raise ValueError("PDF exceeds the 50 MiB limit")

    unfinished = find_unfinished_imports(repo)
    if unfinished:
        raise RuntimeError(
            "Unfinished document import folders found: "
            + ", ".join(unfinished)
        )

    duplicate = repo.find_by_sha256(file_hash)
    if duplicate is not None:
        raise DuplicateDocumentError(duplicate.document_id)

    document = Document.new(
        original_name=source.name,
        sha256=file_hash,
        size_bytes=size_bytes,
        document_type=parent.document_type,
        source_kind="local_import",
    )
    # Keep classification and user-curated metadata; reprocess new bytes later.
    document.metadata = deepcopy(parent.metadata)
    document.provenance = deepcopy(parent.provenance)
    document.validate()

    documents_root = repo.root / "documents"
    documents_root.mkdir(parents=True, exist_ok=True)
    staging = documents_root / f".import-{document.document_id}"
    final_dir = documents_root / document.document_id
    filename = Path(document.file.stored_path).name

    staging_created = False
    final_created = False
    try:
        staging.mkdir(exist_ok=False)
        staging_created = True
        copied_hash = sha256()
        copied_size = 0

        with source.open("rb") as reader, (staging / filename).open("xb") as writer:
            for block in iter(lambda: reader.read(CHUNK_SIZE), b""):
                copied_size += len(block)
                if copied_size > MAX_PDF_BYTES:
                    raise ValueError("PDF exceeded the size limit")
                writer.write(block)
                copied_hash.update(block)
            writer.flush()
            os.fsync(writer.fileno())

        if copied_hash.hexdigest() != file_hash or copied_size != size_bytes:
            raise ValueError("Source PDF changed during copying")

        atomic_json(
            staging / "source_metadata.json",
            {
                "schema_version": 1,
                "source_kind": "local_import",
                "registration_kind": "document_revision",
                "parent_document_id": parent_document_id,
                "change_note": change_note,
                "source_file": {
                    "name": source.name,
                    "sha256": file_hash,
                    "size_bytes": size_bytes,
                    "pages": pages,
                },
            },
        )

        staging.rename(final_dir)
        staging_created = False
        final_created = True

        repo.add(
            document,
            parent_document_id=parent_document_id,
            change_note=change_note,
        )
        info = repo.get_version_info(document.document_id)
        return {
            "status": "imported_version",
            "document_id": document.document_id,
            "parent_document_id": parent_document_id,
            "family_id": info["family_id"],
            "version_number": info["version_number"],
            "stored_path": str(repo.root / document.file.stored_path),
        }

    except BaseException:
        # Never delete the parent or source file.
        if final_created:
            shutil.rmtree(final_dir)
        if staging_created:
            shutil.rmtree(staging)
        raise
