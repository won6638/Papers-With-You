
"""Batch import verified legacy arXiv PDFs into the document library."""

import argparse
from pathlib import Path

from ..model import Paper
from .importer import import_arxiv_pdf
from .legacy import scan_legacy_downloads
from .repository import DocumentRepository
from .settings import open_document_repository


def find_unfinished_imports(repo):
    """Detect unfinished or unregistered import folders."""

    documents_root = repo.root / "documents"

    if not documents_root.exists():
        return []

    if not documents_root.is_dir():
        raise RuntimeError("Document directory is not a directory")

    unfinished = []

    for entry in documents_root.iterdir():
        if entry.name.startswith(".import-"):
            unfinished.append(str(entry))
            continue

        if entry.is_dir() and entry.name.startswith("doc-"):
            registered = repo.get(
                entry.name,
                include_deleted=True,
            )

            if registered is None:
                unfinished.append(str(entry))

    return sorted(unfinished)


def run_legacy_import(
    downloads_root,
    *,
    execute=False,
    library_root=None,
):
    """Preview by default; import only when explicitly authorized."""

    scanned = scan_legacy_downloads(downloads_root)

    report = {
        "mode": "execute" if execute else "preview",
        "source_db": scanned["source_db"],
        "candidate_count": len(scanned["candidates"]),
        "skipped": scanned["skipped"],
        "imported": [],
        "duplicate": [],
        "restored": [],
        "failed": [],
        "unfinished": [],
        "blocked": False,
    }

    # Preview does not open or create a library database.
    if not execute or not scanned["candidates"]:
        return report

    if library_root is None:
        repo = open_document_repository()
    else:
        root = Path(library_root).expanduser()

        if not root.is_absolute():
            raise ValueError("library_root must be absolute")

        repo = DocumentRepository(root)

    with repo:
        unfinished = find_unfinished_imports(repo)

        if unfinished:
            report["unfinished"] = unfinished
            report["blocked"] = True
            return report

        for item in scanned["candidates"]:
            try:
                paper = Paper(**item["paper_data"])

                result = import_arxiv_pdf(
                    repo,
                    paper,
                    item["source_path"],
                    expected_sha256=item["sha256"],
                    expected_size_bytes=item["size_bytes"],
                    legacy_metadata_path=(
                        item["legacy_metadata_path"]
                    ),
                )

                report[result["status"]].append({
                    "paper_key": item["paper_key"],
                    "document_id": result["document_id"],
                    "stored_path": result["stored_path"],
                })

            except Exception as error:
                report["failed"].append({
                    "paper_key": item["paper_key"],
                    "error_type": type(error).__name__,
                    "reason": str(error),
                })

    return report


def main():
    parser = argparse.ArgumentParser(
        description="Preview or import existing arXiv downloads"
    )

    parser.add_argument(
        "--downloads",
        type=Path,
        default=Path.cwd() / "downloads",
    )

    parser.add_argument(
        "--library-root",
        type=Path,
        default=None,
        help="Optional override for the configured library root",
    )

    parser.add_argument(
        "--execute",
        action="store_true",
        help="Copy and register validated PDFs",
    )

    args = parser.parse_args()

    report = run_legacy_import(
        args.downloads,
        execute=args.execute,
        library_root=args.library_root,
    )

    print("\n=== Papers With You: Legacy Batch Import ===")
    print("Mode:", report["mode"])
    print("Candidates:", report["candidate_count"])
    print("Imported:", len(report["imported"]))
    print("Duplicate:", len(report["duplicate"]))
    print("Restored:", len(report["restored"]))
    print("Skipped:", len(report["skipped"]))
    print("Failed:", len(report["failed"]))

    if report["blocked"]:
        print("\nImport blocked: unfinished folders detected.")

        for path in report["unfinished"]:
            print("[UNFINISHED]", path)

    for item in report["skipped"]:
        print(
            "[SKIPPED]",
            item["paper_key"],
            item["reason"],
        )

    for item in report["failed"]:
        print(
            "[FAILED]",
            item["paper_key"],
            item["reason"],
        )

    if not args.execute:
        print("\nPreview only. No document was imported.")

    if report["blocked"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
