
"""Read-only discovery of previously downloaded arXiv papers."""

import argparse
import json
import re
import sqlite3

from contextlib import closing
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from ..model import Paper
from ..service import validate_paper


SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


def _open_legacy_database(db_path: Path):
    """Open SQLite in read-only mode without creating a DB."""

    uri = (
        "file:"
        + quote(db_path.resolve().as_posix(), safe="/:")
        + "?mode=ro"
    )

    return sqlite3.connect(
        uri,
        uri=True,
        timeout=5,
    )


def _resolve_artifact(root, paper, recorded_path):
    """Allow PDFs only inside the expected legacy paper folder."""

    if not isinstance(recorded_path, str):
        raise ValueError("Invalid artifact path")

    if "\\" in recorded_path or ":" in recorded_path:
        raise ValueError("Unsupported artifact path")

    relative = PurePosixPath(recorded_path)

    if (
        relative.is_absolute()
        or len(relative.parts) != 3
        or ".." in relative.parts
        or relative.as_posix() != recorded_path
    ):
        raise ValueError("Unsafe artifact path")

    if relative.parts[:2] != (
        "papers",
        paper.stem,
    ):
        raise ValueError("Artifact belongs to another paper")

    if not relative.name.lower().endswith(".pdf"):
        raise ValueError("Artifact is not a PDF")

    expected_dir = (
        root / "papers" / paper.stem
    ).resolve(strict=True)

    if not expected_dir.is_relative_to(root):
        raise ValueError("Paper folder escapes download root")

    source = (
        root / Path(*relative.parts)
    ).resolve(strict=True)

    if (
        not source.is_file()
        or source.parent != expected_dir
    ):
        raise ValueError("Missing or misplaced PDF")

    return source


def _check_legacy_metadata(
    source_path: Path,
    paper: Paper,
    expected_hash: str,
):
    """Check the optional legacy metadata snapshot."""

    metadata_path = source_path.parent / "metadata.json"

    if not metadata_path.exists():
        return None

    actual_path = metadata_path.resolve(strict=True)

    if (
        not actual_path.is_file()
        or actual_path.parent != source_path.parent
        or actual_path.stat().st_size > 2_000_000
    ):
        raise ValueError("Unsafe legacy metadata file")

    data = json.loads(
        actual_path.read_text(encoding="utf-8")
    )

    if not isinstance(data, dict):
        raise ValueError("Invalid legacy metadata")

    for field, value in (
        ("provider", paper.provider),
        ("paper_id", paper.paper_id),
        ("version", paper.version),
    ):
        if field in data and data[field] != value:
            raise ValueError(
                f"Legacy metadata mismatch: {field}"
            )

    file_info = data.get("file")

    if file_info is not None:
        if not isinstance(file_info, dict):
            raise ValueError("Invalid legacy file metadata")

        recorded = file_info.get("sha256")

        if recorded is not None and recorded != expected_hash:
            raise ValueError("Legacy metadata hash mismatch")

    return str(actual_path)


def scan_legacy_downloads(downloads_root):
    """Discover possible imports without modifying any files.

    Returned candidates are not yet cryptographically verified.
    """

    root = Path(downloads_root).expanduser().resolve()
    db_path = root / "state.sqlite3"

    if not db_path.is_file():
        raise FileNotFoundError(
            f"Legacy database not found: {db_path}"
        )

    with closing(
        _open_legacy_database(db_path)
    ) as db:

        db.row_factory = sqlite3.Row

        version = db.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        if version != 1:
            raise ValueError(
                f"Unsupported legacy database version: {version}"
            )

        rows = db.execute(
            """
            SELECT
                p.key AS paper_key,
                p.metadata AS paper_metadata,
                a.path AS artifact_path,
                a.sha256 AS artifact_sha256,
                a.bytes AS artifact_bytes
            FROM artifacts AS a
            JOIN papers AS p
                ON p.key = a.key
            ORDER BY p.key
            """
        ).fetchall()

    result = {
        "source_db": str(db_path),
        "candidates": [],
        "skipped": [],
    }

    for row in rows:
        key = row["paper_key"]

        try:
            paper = Paper(
                **json.loads(row["paper_metadata"])
            )

            validate_paper(paper)

            if paper.key != key:
                raise ValueError(
                    "Paper identity does not match DB key"
                )

            expected_hash = row["artifact_sha256"]
            expected_bytes = row["artifact_bytes"]

            if (
                not isinstance(expected_hash, str)
                or not SHA256_PATTERN.fullmatch(expected_hash)
            ):
                raise ValueError(
                    "Invalid recorded SHA-256"
                )

            if (
                type(expected_bytes) is not int
                or expected_bytes < 1
            ):
                raise ValueError(
                    "Invalid recorded file size"
                )

            source = _resolve_artifact(
                root,
                paper,
                row["artifact_path"],
            )

            if source.stat().st_size != expected_bytes:
                raise ValueError(
                    "File size differs from DB record"
                )

            legacy_metadata_path = _check_legacy_metadata(
                source,
                paper,
                expected_hash,
            )

            result["candidates"].append({
                "paper_key": key,
                "paper_data": paper.data(),
                "title": paper.title,
                "source_path": str(source),
                "sha256": expected_hash,
                "size_bytes": expected_bytes,
                "legacy_metadata_path": legacy_metadata_path,
                "status": "pending_validation",
            })

        except Exception as error:
            result["skipped"].append({
                "paper_key": key,
                "reason": (
                    f"{type(error).__name__}: {error}"
                ),
            })

    return result


def main():
    parser = argparse.ArgumentParser(
        description="Preview legacy arXiv PDF imports"
    )

    parser.add_argument(
        "--downloads",
        type=Path,
        default=Path.cwd() / "downloads",
        help="Existing arXiv download directory",
    )

    args = parser.parse_args()

    report = scan_legacy_downloads(
        args.downloads
    )

    print("\n=== Papers With You: Legacy Import Preview ===")
    print("Source DB:", report["source_db"])
    print("Candidates:", len(report["candidates"]))
    print("Skipped:", len(report["skipped"]))

    for item in report["candidates"]:
        print(
            "[CANDIDATE]",
            item["paper_key"],
            "|",
            item["title"],
        )

    for item in report["skipped"]:
        print(
            "[SKIPPED]",
            item["paper_key"],
            "|",
            item["reason"],
        )

    print(
        "\nPreview only: no files copied, "
        "no documents registered."
    )


if __name__ == "__main__":
    main()
