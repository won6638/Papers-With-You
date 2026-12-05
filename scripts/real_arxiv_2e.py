
"""2-E: controlled real-arXiv verification with three exact IDs."""

import argparse
import hashlib
import json
import sqlite3

from contextlib import closing
from pathlib import Path

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.repository import DocumentRepository
from PapersWithYou.model import Paper, Profile, atomic_json
from PapersWithYou.service import validate_pdf, validate_paper


PAPERS = {
    "1706.03762": "Attention Is All You Need",
    "1810.04805": "BERT: Pre-training of Deep Bidirectional Transformers",
    "1412.6980": "Adam: A Method for Stochastic Optimization",
}

ROOT = Path("local-verification/real-arxiv-2e").resolve()
PLAN = ROOT / "plan.json"
DOWNLOADS = ROOT / "downloads"
LIBRARY = ROOT / "library"

SUCCESS = {"complete", "cached", "recovered"}


def application():
    return PapersWithYouApp(
        app_dir=ROOT,
        output_dir=DOWNLOADS,
        library_root=LIBRARY,
    )


def load_plan():
    if not PLAN.is_file():
        raise RuntimeError(
            "No plan yet. Run 'preview' first."
        )

    data = json.loads(
        PLAN.read_text(encoding="utf-8")
    )

    if (
        data.get("schema_version") != 1
        or data.get("requested_ids") != list(PAPERS)
        or not isinstance(data.get("run_id"), str)
        or not isinstance(data.get("papers"), list)
        or len(data["papers"]) != len(PAPERS)
        or {
            item["paper_id"]
            for item in data["papers"]
        } != set(PAPERS)
    ):
        raise RuntimeError(
            "Plan does not match the expected three papers."
        )

    return data


def preview():
    """Retrieve real arXiv metadata without downloading PDFs."""

    if PLAN.exists():
        plan = load_plan()
        print(
            "Using saved preview; no new network request."
        )

    else:
        app = application()

        result = app.search(
            Profile(
                categories=[],
                ids=list(PAPERS),
                max_results=3,
                max_file_mb=40,
                max_total_mb=120,
            )
        )

        candidates = result["candidates"]

        if (
            len(candidates) != 3
            or {
                paper["paper_id"]
                for paper in candidates
            } != set(PAPERS)
        ):
            raise RuntimeError(
                "The arXiv response did not contain exactly "
                "the three requested papers. "
                "No download plan was saved. "
                f"Returned IDs: "
                f"{[p['paper_id'] for p in candidates]}"
            )

        plan = {
            "schema_version": 1,
            "requested_ids": list(PAPERS),
            "run_id": result["run_id"],
            "papers": [
                {
                    "position": paper["position"],
                    "paper_id": paper["paper_id"],
                    "version": paper["version"],
                    "title": paper["title"],
                }
                for paper in candidates
            ],
        }

        atomic_json(PLAN, plan)

    print("\n=== REAL arXiv 2-E PREVIEW ===")

    for item in plan["papers"]:
        print(
            f"{item['position']}. "
            f"{item['paper_id']}{item['version']}"
            f" | {item['title']}"
        )

    print("Plan:", PLAN)
    print(
        "PDF downloads require the separate "
        "'download --execute' command."
    )


def checked_run(app, plan):
    """Ensure the saved run still matches our preview."""

    run = app.get_run(plan["run_id"])

    by_position = {
        job["position"]: job
        for job in run["jobs"]
    }

    for expected in plan["papers"]:
        job = by_position.get(expected["position"])

        if job is None:
            raise RuntimeError(
                "A planned run position is missing."
            )

        data = job["paper"]

        if (
            data["paper_id"] != expected["paper_id"]
            or data["version"] != expected["version"]
        ):
            raise RuntimeError(
                "Saved arXiv run differs from the preview plan."
            )

    return run


def show_registration(result):
    print("ArXiv run status:", result["status"])

    registration = result["library_registration"]

    for key in (
        "imported",
        "duplicate",
        "restored",
        "failed",
    ):
        print(f"{key}: {len(registration[key])}")

    for item in registration["failed"]:
        print("[FAILED]", item)

    if (
        result["status"] != "complete"
        or registration["failed"]
    ):
        print(
            "Check the run report, correct the problem, "
            "then use 'resume --execute'."
        )


def run_download(action, execute):
    """Download only after explicit approval."""

    plan = load_plan()
    app = application()

    checked_run(app, plan)

    if not execute:
        print(
            "No files downloaded. "
            "Add --execute to authorize the action."
        )
        preview()
        return

    if action == "download":
        positions = [
            item["position"]
            for item in plan["papers"]
        ]

        result = app.download(
            plan["run_id"],
            positions,
        )

    else:
        result = app.resume(
            plan["run_id"]
        )

    show_registration(result)

    atomic_json(
        ROOT / f"last-{action}-result.json",
        result,
    )


def hash_file(path):
    """Calculate SHA-256 without loading the whole PDF into RAM."""

    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(
            lambda: stream.read(1024 * 1024),
            b"",
        ):
            digest.update(chunk)

    return digest.hexdigest()


def check_metadata_snapshot(
    snapshot_path: Path,
    current_path: Path,
    *,
    expected_sha256: str,
    expected_bytes: int,
) -> None:
    """Compare stable metadata while allowing validation time to change."""

    try:
        snapshot = json.loads(
            Path(snapshot_path).read_text(encoding="utf-8")
        )

        current = json.loads(
            Path(current_path).read_text(encoding="utf-8")
        )

    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
    ) as error:
        raise AssertionError(
            f"Metadata cannot be read: {error}"
        ) from error

    if (
        not isinstance(snapshot, dict)
        or not isinstance(current, dict)
    ):
        raise AssertionError(
            "Metadata JSON must contain an object"
        )

    # Both records must describe the PDF we actually verified.
    for label, data in (
        ("snapshot", snapshot),
        ("current", current),
    ):
        file_info = data.get("file")

        if not isinstance(file_info, dict):
            raise AssertionError(
                f"{label} is missing file metadata"
            )

        if (
            file_info.get("sha256") != expected_sha256
            or file_info.get("bytes") != expected_bytes
        ):
            raise AssertionError(
                f"{label} PDF hash/size mismatch"
            )

    # A new validation timestamp is expected after resume().
    previous = {
        key: value
        for key, value in snapshot.items()
        if key != "validated_at"
    }

    latest = {
        key: value
        for key, value in current.items()
        if key != "validated_at"
    }

    if previous != latest:
        changed_fields = sorted(
            key
            for key in (previous.keys() | latest.keys())
            if previous.get(key) != latest.get(key)
        )

        raise AssertionError(
            "Stable metadata fields differ: "
            + ", ".join(changed_fields)
        )


def verify():
    """Audit the actual PDF files, SQLite records and metadata."""

    plan = load_plan()
    app = application()

    run = checked_run(app, plan)

    if not (LIBRARY / "library.sqlite3").is_file():
        raise RuntimeError(
            "Document library does not exist yet."
        )

    failed = []
    passed = []

    old_uri = (
        (DOWNLOADS / "state.sqlite3").as_uri()
        + "?mode=ro"
    )

    with (
        closing(
            sqlite3.connect(
                old_uri,
                uri=True,
            )
        ) as old_db,
        DocumentRepository(LIBRARY) as repo,
    ):
        old_db.row_factory = sqlite3.Row

        by_id = {
            job["paper"]["paper_id"]: job
            for job in run["jobs"]
        }

        for paper_id in PAPERS:
            try:
                job = by_id[paper_id]

                if (
                    not job["selected"]
                    or job["status"] not in SUCCESS
                ):
                    raise AssertionError(
                        "Paper is not in a successful "
                        "selected state"
                    )

                paper = Paper(**job["paper"])
                validate_paper(paper)

                source = Path(
                    job["pdf_path"]
                ).resolve(strict=True)

                if not source.is_relative_to(DOWNLOADS):
                    raise AssertionError(
                        "Original PDF is outside downloads"
                    )

                original_hash, size, pages = validate_pdf(
                    source
                )

                artifact = old_db.execute(
                    """
                    SELECT sha256, bytes
                    FROM artifacts
                    WHERE key = ?
                    """,
                    (paper.key,),
                ).fetchone()

                if (
                    artifact is None
                    or artifact["sha256"] != original_hash
                    or artifact["bytes"] != size
                ):
                    raise AssertionError(
                        "Original differs from arXiv DB record"
                    )

                document = repo.find_by_sha256(
                    original_hash,
                    include_deleted=False,
                )

                if document is None:
                    raise AssertionError(
                        "No active Document matches the PDF hash"
                    )

                if (
                    document.source.kind != "arxiv"
                    or document.source.reference != paper.key
                    or document.metadata.identifiers.get(
                        "arxiv"
                    ) != paper_id + paper.version
                    or document.metadata.title != paper.title
                ):
                    raise AssertionError(
                        "Document metadata/source mismatch"
                    )

                managed = (
                    LIBRARY / document.file.stored_path
                ).resolve(strict=True)

                if not managed.is_relative_to(LIBRARY):
                    raise AssertionError(
                        "Managed PDF escapes the library"
                    )

                if (
                    managed.stat().st_size != size
                    or hash_file(managed) != original_hash
                ):
                    raise AssertionError(
                        "Managed PDF is not byte-identical"
                    )

                legacy = (
                    managed.parent / "legacy_metadata.json"
                )

                original_meta = (
                    source.parent / "metadata.json"
                )

                
                check_metadata_snapshot(
                    legacy,
                    original_meta,
                    expected_sha256=original_hash,
                    expected_bytes=size,
                )

                passed.append({
                    "id": paper_id,
                    "version": paper.version,
                    "pages": pages,
                    "sha256": original_hash,
                    "document_id": document.document_id,
                })

                print(
                    f"[PASS] {paper_id}{paper.version}: "
                    f"{pages} pages, "
                    f"{document.document_id}"
                )

            except Exception as error:
                failed.append({
                    "id": paper_id,
                    "error": (
                        f"{type(error).__name__}: {error}"
                    ),
                })

                print(
                    f"[FAIL] {paper_id}: "
                    f"{failed[-1]['error']}"
                )

        listed = repo.list_documents(limit=1000)

        if len(listed) != 3:
            failed.append({
                "id": "library_count",
                "error": (
                    "Expected 3 active documents; "
                    f"found {len(listed)}"
                ),
            })

    report = {
        "passed": passed,
        "failed": failed,
        "library": str(LIBRARY),
    }

    atomic_json(
        ROOT / "verification.json",
        report,
    )

    print(
        f"\nVerified {len(passed)}/3 PDFs; "
        f"failures={len(failed)}"
    )

    print("Library:", LIBRARY)

    print(
        f'GUI: python PapersWithYouGUI.py '
        f'--library-root "{LIBRARY}"'
    )

    if failed:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "action",
        choices=(
            "preview",
            "download",
            "resume",
            "verify",
        ),
    )

    parser.add_argument(
        "--execute",
        action="store_true",
        help="Explicit authorization for PDF download or resume",
    )

    args = parser.parse_args()

    if args.action == "preview":
        preview()

    elif args.action == "verify":
        verify()

    else:
        run_download(
            args.action,
            args.execute,
        )


if __name__ == "__main__":
    main()
