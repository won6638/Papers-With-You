
"""Offline end-to-end smoke test for Papers With You."""

from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.model import Paper, Profile


def make_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)

    stream = BytesIO()
    writer.write(stream)

    return stream.getvalue()


def main():
    # Use a fresh, isolated directory for each test run.
    root = (
        Path("local-verification").resolve()
        / f"gui-smoke-{uuid4().hex[:8]}"
    )

    downloads = root / "downloads"
    library = root / "library"

    pdf_data = make_pdf()

    paper = Paper(
        provider="arxiv",
        paper_id="2601.00001",
        version="v1",
        title="Papers With You - GUI Integration Test",
        authors=["Test Author"],
        abstract="Offline integration test document",
        categories=["cs.AI"],
        published="2026-01-01",
        updated="2026-01-02",
        landing_url="https://arxiv.org/abs/2601.00001v1",
        pdf_url="https://arxiv.org/pdf/2601.00001v1",
    )

    class FakeClient:
        def __init__(self, callback, contact):
            self.bytes_received = 0
            self.total_limit = 0

        def fetch(self, url, path, limit, purpose):
            if len(pdf_data) > limit:
                raise ValueError("Test PDF exceeds file limit")

            Path(path).write_bytes(pdf_data)
            self.bytes_received += len(pdf_data)

    app = PapersWithYouApp(
        app_dir=root,
        output_dir=downloads,
        library_root=library,
    )

    # Replace only external network operations.
    with (
        patch(
            "PapersWithYou.application.arxiv_search",
            return_value=([paper], 1),
        ),
        patch(
            "PapersWithYou.application.Client",
            FakeClient,
        ),
    ):
        search_result = app.search(
            Profile(categories=["cs.AI"])
        )

        run_id = search_result["run_id"]

        first = app.download(run_id, [1])
        second = app.resume(run_id)

    first_registration = first["library_registration"]
    second_registration = second["library_registration"]

    # Verify automatic registration and duplicate prevention.
    assert first["status"] == "complete", first
    assert len(first_registration["imported"]) == 1, first_registration
    assert len(first_registration["failed"]) == 0, first_registration
    assert len(second_registration["duplicate"]) == 1, second_registration

    documents = app.list_documents()

    assert len(documents) == 1, documents

    document = documents[0]

    assert document["metadata"]["title"] == paper.title

    stored = library / document["file"]["stored_path"]

    assert stored.read_bytes() == pdf_data
    assert (stored.parent / "legacy_metadata.json").is_file()

    # Ensure that the original download still exists.
    job = app.get_run(run_id)["jobs"][0]
    original = Path(job["pdf_path"])

    assert original.read_bytes() == pdf_data

    print("\n=== GUI Integration Smoke Test ===")
    print("Result: PASS")
    print("First registration: imported 1")
    print("Second registration: duplicate 1")
    print("Registered documents:", len(documents))
    print("Document title:", document["metadata"]["title"])
    print("Original PDF:", original)
    print("Managed PDF:", stored)

    print("\nOpen this test library in the desktop GUI:")
    print(
        f'python PapersWithYouGUI.py '
        f'--library-root "{library}"'
    )


if __name__ == "__main__":
    main()
