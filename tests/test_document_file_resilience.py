
"""2-E F1-F3: file corruption and filesystem failure tests.

All tests are offline and use temporary directories.
"""

import errno
import hashlib
import unittest

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.model import Paper, Profile
from PapersWithYou.service import validate_pdf
from PapersWithYou.documents.importer import import_arxiv_pdf


def make_pdf(title):
    """Create a valid PDF with a distinct SHA-256."""

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_metadata({"/Title": title})

    output = BytesIO()
    writer.write(output)

    return output.getvalue()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class FileResilienceTests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.downloads = self.root / "downloads"
        self.library = self.root / "library"

        self.app = PapersWithYouApp(
            app_dir=self.root,
            output_dir=self.downloads,
            library_root=self.library,
        )

        self.paper = Paper(
            provider="arxiv",
            paper_id="2601.00001",
            version="v1",
            title="File Resilience Test",
            authors=["Test Author"],
            abstract="Filesystem failure test",
            categories=["cs.AI"],
            published="2026-01-01",
            updated="2026-01-02",
            landing_url="https://arxiv.org/abs/2601.00001v1",
            pdf_url="https://arxiv.org/pdf/2601.00001v1",
        )

        self.pdf_data = make_pdf("Original PDF")

    def create_run(self):
        """Create a run without contacting arXiv."""

        with patch(
            "PapersWithYou.application.arxiv_search",
            return_value=([self.paper], 1),
        ):
            result = self.app.search(
                Profile(categories=["cs.AI"])
            )

        return result["run_id"]

    def fake_client(self, payload, calls=None):
        """Replace actual network downloads with fixed bytes."""

        if calls is None:
            calls = []

        class FakeClient:

            def __init__(self, callback, contact):
                self.bytes_received = 0
                self.total_limit = None

            def fetch(self, url, path, limit, stage):
                calls.append(url)

                if len(payload) > limit:
                    raise ValueError("Test payload exceeds limit")

                Path(path).write_bytes(payload)

                self.bytes_received += len(payload)

                return len(payload)

        return FakeClient

    def download(self, run_id, payload):
        with patch(
            "PapersWithYou.application.Client",
            self.fake_client(payload),
        ):
            return self.app.download(run_id, [1])

    def resume(self, run_id, payload, calls=None):
        with patch(
            "PapersWithYou.application.Client",
            self.fake_client(payload, calls),
        ):
            return self.app.resume(run_id)

    # -----------------------------------------------------
    # F1. Invalid PDF received from the server
    # -----------------------------------------------------

    def test_f1_invalid_pdf_then_resume(self):
        run_id = self.create_run()

        invalid_data = (
            b"<html><body>Temporary server error</body></html>"
        )

        first = self.download(run_id, invalid_data)

        self.assertEqual(first["status"], "partial")

        job = self.app.get_run(run_id)["jobs"][0]

        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["reason"], "not_pdf")
        self.assertIsNone(job["pdf_path"])

        self.assertEqual(
            len(first["library_registration"]["imported"]),
            0,
        )

        self.assertEqual(len(self.app.list_documents()), 0)

        # A rejected PDF must not remain as a completed file.
        paper_dir = (
            self.downloads / "papers" / self.paper.stem
        )

        self.assertFalse(
            (paper_dir / "paper.pdf.part").exists()
        )

        # Recover using a valid PDF.
        recovered = self.resume(run_id, self.pdf_data)

        self.assertEqual(recovered["status"], "complete")

        self.assertEqual(
            len(recovered["library_registration"]["imported"]),
            1,
        )

        self.assertEqual(len(self.app.list_documents()), 1)

        job = self.app.get_run(run_id)["jobs"][0]

        original = Path(job["pdf_path"])

        self.assertEqual(
            original.read_bytes(),
            self.pdf_data,
        )

        self.assertFalse(
            (paper_dir / "paper.pdf.part").exists()
        )

    # -----------------------------------------------------
    # F2. Previously downloaded PDF is replaced by another
    # valid but different PDF.
    # -----------------------------------------------------

    def test_f2_tampered_valid_pdf_is_refetched(self):
        run_id = self.create_run()

        first = self.download(run_id, self.pdf_data)

        self.assertEqual(first["status"], "complete")

        self.assertEqual(
            len(first["library_registration"]["imported"]),
            1,
        )

        document = self.app.list_documents()[0]

        managed = (
            self.library / document["file"]["stored_path"]
        )

        original = Path(
            self.app.get_run(run_id)["jobs"][0]["pdf_path"]
        )

        expected_hash = sha256(self.pdf_data)

        self.assertEqual(
            document["file"]["sha256"],
            expected_hash,
        )

        self.assertEqual(managed.read_bytes(), self.pdf_data)

        # Inject corruption: the replacement is still a valid PDF.
        tampered_pdf = make_pdf("Tampered PDF")

        self.assertNotEqual(
            sha256(tampered_pdf),
            expected_hash,
        )

        original.write_bytes(tampered_pdf)

        # Structural validation still succeeds.
        tampered_hash, _, _ = validate_pdf(original)

        self.assertNotEqual(
            tampered_hash,
            expected_hash,
        )

        # Managed library copy must remain untouched.
        self.assertEqual(
            managed.read_bytes(),
            self.pdf_data,
        )

        # Resume should detect the mismatch and download again.
        calls = []

        recovered = self.resume(
            run_id,
            self.pdf_data,
            calls,
        )

        self.assertEqual(recovered["status"], "complete")

        # Exactly one new network fetch was required.
        self.assertEqual(len(calls), 1)

        self.assertEqual(
            len(recovered["library_registration"]["duplicate"]),
            1,
        )

        self.assertEqual(
            len(recovered["library_registration"]["imported"]),
            0,
        )

        self.assertEqual(original.read_bytes(), self.pdf_data)
        self.assertEqual(managed.read_bytes(), self.pdf_data)

        self.assertEqual(len(self.app.list_documents()), 1)

    # -----------------------------------------------------
    # F3. Filesystem write failure during library import
    # -----------------------------------------------------

    def test_f3_library_copy_failure_then_resume(self):
        run_id = self.create_run()

        def fail_during_copy(*args, **kwargs):
            """Inject ENOSPC only inside the importer."""

            with patch(
                "PapersWithYou.documents.importer.os.fsync",
                side_effect=OSError(
                    errno.ENOSPC,
                    "Simulated disk full",
                ),
            ):
                return import_arxiv_pdf(*args, **kwargs)

        with (
            patch(
                "PapersWithYou.application.Client",
                self.fake_client(self.pdf_data),
            ),
            patch(
                "PapersWithYou.documents.auto_register.import_arxiv_pdf",
                side_effect=fail_during_copy,
            ),
        ):
            first = self.app.download(run_id, [1])

        # The arXiv download should still be successful.
        self.assertEqual(first["status"], "complete")

        failures = first["library_registration"]["failed"]

        self.assertEqual(len(failures), 1)

        self.assertEqual(
            failures[0]["error_type"],
            "OSError",
        )

        # No incomplete Document may appear in SQLite.
        self.assertEqual(len(self.app.list_documents()), 0)

        original = Path(
            self.app.get_run(run_id)["jobs"][0]["pdf_path"]
        )

        self.assertTrue(original.is_file())
        self.assertEqual(original.read_bytes(), self.pdf_data)

        # Temporary import directories should be removed.
        document_root = self.library / "documents"

        if document_root.exists():
            self.assertEqual(
                list(document_root.iterdir()),
                [],
            )

        # The PDF is already downloaded, so retry only
        # the registration without another network request.
        calls = []

        recovered = self.resume(
            run_id,
            self.pdf_data,
            calls,
        )

        self.assertEqual(recovered["status"], "complete")

        self.assertEqual(
            len(recovered["library_registration"]["imported"]),
            1,
        )

        self.assertEqual(
            len(recovered["library_registration"]["failed"]),
            0,
        )

        # Cached original: no second download.
        self.assertEqual(len(calls), 0)

        documents = self.app.list_documents()

        self.assertEqual(len(documents), 1)

        managed = (
            self.library / documents[0]["file"]["stored_path"]
        )

        self.assertEqual(managed.read_bytes(), self.pdf_data)

        # Source file remains unchanged after recovery.
        self.assertEqual(original.read_bytes(), self.pdf_data)


if __name__ == "__main__":
    unittest.main()
