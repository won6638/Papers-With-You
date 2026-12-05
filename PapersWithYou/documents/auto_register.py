
"""Register successfully collected arXiv PDFs in the document library."""

from contextlib import closing
from pathlib import Path, PureWindowsPath
from urllib.parse import quote
import json
import sqlite3

from ..model import Paper
from .importer import import_arxiv_pdf
from .repository import DocumentRepository
from .legacy_batch import find_unfinished_imports


SUCCESS_STATES = ("complete", "cached", "recovered")


def _source_pdf(root, paper, recorded_path):
    """Accept safe Windows or POSIX artifact paths."""

    if not isinstance(recorded_path, str) or not recorded_path:
        raise ValueError("Missing artifact path")

    relative = PureWindowsPath(recorded_path)
    parts = relative.parts

    if (
        relative.is_absolute()
        or relative.drive
        or len(parts) != 3
        or ".." in parts
        or parts[:2] != ("papers", paper.stem)
        or not parts[2].lower().endswith(".pdf")
    ):
        raise ValueError("Unsafe artifact path")

    expected = (root / "papers" / paper.stem).resolve(
        strict=True
    )

    if not expected.is_relative_to(root):
        raise ValueError("Artifact directory escapes download root")

    source = root.joinpath(*parts).resolve(strict=True)

    if not source.is_file() or source.parent != expected:
        raise ValueError("PDF is missing or misplaced")

    return source


def register_arxiv_run(download_root, run_id, library_root):
    """Register selected, successfully collected PDFs only.

    The arXiv database is read-only during this operation.
    Individual import failures are recorded and processing continues.
    """

    if not isinstance(run_id, str) or not run_id:
        raise ValueError("Invalid run ID")

    root = Path(download_root).expanduser().resolve()

    db_path = root / "state.sqlite3"

    if not db_path.is_file():
        raise FileNotFoundError(db_path)

    uri = (
        "file:"
        + quote(db_path.resolve().as_posix(), safe="/:")
        + "?mode=ro"
    )

    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row

        rows = db.execute(
            """
            SELECT
                j.key AS paper_key,
                p.metadata AS paper_metadata,
                a.path AS artifact_path,
                a.sha256 AS artifact_sha256,
                a.bytes AS artifact_bytes
            FROM jobs AS j
            JOIN papers AS p
                ON p.key = j.key
            LEFT JOIN artifacts AS a
                ON a.key = j.key
            WHERE j.run_id = ?
              AND j.selected = 1
              AND j.status IN (?, ?, ?)
            ORDER BY j.position
            """,
            (run_id, *SUCCESS_STATES),
        ).fetchall()

    report = {
        "imported": [],
        "duplicate": [],
        "restored": [],
        "failed": [],
    }

    if not rows:
        return report
    with DocumentRepository(library_root) as repo:

        # Detect folders left behind by a process crash.
        # Never silently overwrite or delete these folders.
        unfinished = find_unfinished_imports(repo)

        if unfinished:
            report["failed"].append({
                "paper_key": None,
                "error_type": "UnfinishedImportError",
                "reason": (
                    "Unfinished document import folders found. "
                    "Manual review is required: "
                    + ", ".join(unfinished)
                ),
            })

            return report

        for row in rows:
            key = row["paper_key"]

            try:
                paper = Paper(
                    **json.loads(row["paper_metadata"])
                )

                if paper.key != key:
                    raise ValueError("Paper key mismatch")

                source = _source_pdf(
                    root,
                    paper,
                    row["artifact_path"],
                )

                metadata = source.parent / "metadata.json"

                result = import_arxiv_pdf(
                    repo,
                    paper,
                    source,
                    expected_sha256=row["artifact_sha256"],
                    expected_size_bytes=row["artifact_bytes"],
                    legacy_metadata_path=(
                        metadata if metadata.exists() else None
                    ),
                )

                report[result["status"]].append({
                    "paper_key": key,
                    "document_id": result["document_id"],
                    "stored_path": result["stored_path"],
                })

            except Exception as error:
                report["failed"].append({
                    "paper_key": key,
                    "error_type": type(error).__name__,
                    "reason": str(error),
                })

    return report
