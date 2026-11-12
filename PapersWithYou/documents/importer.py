
"""Safely import an existing arXiv PDF into a managed document library."""

from hashlib import sha256
from pathlib import Path
import json
import os
import shutil

from ..model import Paper, atomic_json
from .adapters import prepare_arxiv_document
from .repository import DocumentRepository, DuplicateDocumentError


def _hash_file(path: Path) -> str:
    digest = sha256()

    with path.open('rb') as stream:
        for chunk in iter(
            lambda: stream.read(1024 * 1024),
            b'',
        ):
            digest.update(chunk)

    return digest.hexdigest()


def _reuse_existing(
    repo: DocumentRepository,
    file_hash: str,
) -> dict | None:
    """Reuse a registered file, restoring it if logically deleted."""

    existing = repo.find_by_sha256(file_hash)

    if existing is None:
        return None

    existing_file = repo.root / existing.file.stored_path

    if (
        not existing_file.is_file()
        or _hash_file(existing_file) != existing.file.sha256
    ):
        raise RuntimeError(
            'A registered document has a missing or modified file; '
            'repair it before importing a duplicate.'
        )

    was_deleted = repo.get(existing.document_id) is None

    if was_deleted and not repo.restore(existing.document_id):
        raise RuntimeError(
            'Could not restore the existing document'
        )

    return {
        'status': 'restored' if was_deleted else 'duplicate',
        'document_id': existing.document_id,
        'stored_path': str(existing_file),
    }


def import_arxiv_pdf(
    repo: DocumentRepository,
    paper: Paper,
    pdf_path: str | Path,
    *,
    expected_sha256=None,
    expected_size_bytes=None,
    legacy_metadata_path=None,
) -> dict:
    """Copy and register an arXiv PDF.

    The source file is not modified or deleted.
    The caller owns the repository connection.
    """

    if not isinstance(repo, DocumentRepository):
        raise TypeError(
            'repo must be a DocumentRepository'
        )

    source = Path(pdf_path).expanduser().resolve(strict=True)

    # Step 1: Validate and convert Paper into Document.
    doc = prepare_arxiv_document(paper, source)
    
    
    # Verify that the PDF still matches the legacy DB record.
    if (
        expected_sha256 is not None
        and doc.file.sha256 != expected_sha256
    ):
        raise ValueError(
            "PDF SHA-256 differs from the legacy database"
        )

    if (
        expected_size_bytes is not None
        and doc.file.size_bytes != expected_size_bytes
    ):
        raise ValueError(
            "PDF size differs from the legacy database"
        )

    # Read and validate the optional original metadata snapshot.
    legacy_metadata_bytes = None

    if legacy_metadata_path is not None:
        metadata_path = Path(
            legacy_metadata_path
        ).expanduser().resolve(strict=True)

        if metadata_path != source.parent / "metadata.json":
            raise ValueError(
                "Legacy metadata is not beside the source PDF"
            )

        with metadata_path.open("rb") as stream:
            legacy_metadata_bytes = stream.read(2_000_001)

        if len(legacy_metadata_bytes) > 2_000_000:
            raise ValueError("Legacy metadata is too large")

        raw_metadata = json.loads(
            legacy_metadata_bytes.decode("utf-8")
        )

        if not isinstance(raw_metadata, dict):
            raise ValueError("Invalid legacy metadata")

        for name, value in (
            ("provider", paper.provider),
            ("paper_id", paper.paper_id),
            ("version", paper.version),
        ):
            if (
                name in raw_metadata
                and raw_metadata[name] != value
            ):
                raise ValueError(
                    f"Legacy metadata mismatch: {name}"
                )

        file_info = raw_metadata.get("file")

        if file_info is not None:
            if not isinstance(file_info, dict):
                raise ValueError("Invalid legacy file metadata")

            if (
                "sha256" in file_info
                and file_info["sha256"] != doc.file.sha256
            ):
                raise ValueError(
                    "Legacy metadata hash mismatch"
                )


    # Step 2: Reuse an identical registered file.
    existing = _reuse_existing(repo, doc.file.sha256)

    if existing is not None:
        return existing

    doc.processing['metadata'] = 'completed'

    # Step 3: Create a private staging directory.
    documents_root = repo.root / 'documents'
    documents_root.mkdir(parents=True, exist_ok=True)

    staging = documents_root / f'.import-{doc.document_id}'
    final_dir = documents_root / doc.document_id

    target_name = Path(doc.file.stored_path).name

    created_staging = False
    created_final = False

    try:
        staging.mkdir(exist_ok=False)
        created_staging = True

        target = staging / target_name

        copied_hash = sha256()
        copied_size = 0

        # Step 4: Copy in chunks and calculate the copy's SHA-256.
        with (
            source.open('rb') as input_file,
            target.open('xb') as output_file,
        ):
            for chunk in iter(
                lambda: input_file.read(1024 * 1024),
                b'',
            ):
                output_file.write(chunk)
                copied_hash.update(chunk)
                copied_size += len(chunk)

            output_file.flush()
            os.fsync(output_file.fileno())

        # Step 5: Reject incomplete or changed copies.
        if (
            copied_hash.hexdigest() != doc.file.sha256
            or copied_size != doc.file.size_bytes
        ):
            raise ValueError(
                'Source PDF changed during copying'
            )

        # Step 6: Preserve the original Paper record.
        atomic_json(
            staging / 'source_metadata.json',
            {
                'schema_version': 1,
                'provider': 'arxiv',
                'paper': paper.data(),
                'source_file': {
                    'name': source.name,
                    'sha256': doc.file.sha256,
                    'size_bytes': doc.file.size_bytes,
                },
            },
        )
        
        
        # Preserve the original legacy JSON bytes, if available.
        if legacy_metadata_bytes is not None:
            with (
                staging / "legacy_metadata.json"
            ).open("xb") as stream:
                stream.write(legacy_metadata_bytes)
                stream.flush()
                os.fsync(stream.fileno())


        # Step 7: Make the completed folder visible.
        staging.rename(final_dir)
        created_staging = False
        created_final = True

        # Step 8: Register the document only after the copy.
        repo.add(doc)

        return {
            'status': 'imported',
            'document_id': doc.document_id,
            'stored_path': str(
                repo.root / doc.file.stored_path
            ),
        }

    except DuplicateDocumentError:
        # Another import may have registered the same SHA-256.
        if created_final:
            shutil.rmtree(final_dir)

        if created_staging:
            shutil.rmtree(staging)

        existing = _reuse_existing(
            repo,
            doc.file.sha256,
        )

        if existing is None:
            raise

        return existing

    except BaseException:
        # Clean files created by this unsuccessful import.
        if created_final:
            shutil.rmtree(final_dir)

        if created_staging:
            shutil.rmtree(staging)

        raise
