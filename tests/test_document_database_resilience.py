
"""2-E D1-D3: SQLite failure and recovery tests.

These tests are offline and use isolated temporary directories.
"""

import sqlite3
import unittest

from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.repository import DocumentRepository
from PapersWithYou.model import Paper, Profile


def make_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_metadata({"/Title": "Database Resilience Test"})

    output = BytesIO()
    writer.write(output)

    return output.getvalue()


class DatabaseResilienceTests(unittest.TestCase):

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

        self.pdf_data = make_pdf()

        self.paper = Paper(
            provider="arxiv",
            paper_id="2601.00001",
            version="v1",
            title="Database Resilience Test",
            authors=["Test Author"],
            abstract="SQLite recovery test",
            categories=["cs.AI"],
            published="2026-01-01",
            updated="2026-01-02",
            landing_url="https://arxiv.org/abs/2601.00001v1",
            pdf_url="https://arxiv.org/pdf/2601.00001v1",
        )

    def create_run(self):
        """Create the search result without network access."""

        with patch(
            "PapersWithYou.application.arxiv_search",
            return_value=([self.paper], 1),
        ):
            result = self.app.search(
                Profile(categories=["cs.AI"])
            )

        return result["run_id"]

    def fake_client(self, calls):
        payload = self.pdf_data

        class FakeClient:

            def __init__(self, callback, contact):
                self.bytes_received = 0
                self.total_limit = None

            def fetch(self, url, path, limit, stage):
                calls.append(url)

                if len(payload) > limit:
                    raise ValueError("PDF exceeds test limit")

                Path(path).write_bytes(payload)
                self.bytes_received += len(payload)

                return len(payload)

        return FakeClient

    def download(self, run_id, calls=None):
        if calls is None:
            calls = []

        with patch(
            "PapersWithYou.application.Client",
            self.fake_client(calls),
        ):
            return self.app.download(run_id, [1])

    def resume(self, run_id, calls=None):
        if calls is None:
            calls = []

        with patch(
            "PapersWithYou.application.Client",
            self.fake_client(calls),
        ):
            return self.app.resume(run_id)

    def original_pdf(self, run_id):
        job = self.app.get_run(run_id)["jobs"][0]
        return Path(job["pdf_path"])

    # --------------------------------------------------
    # D1: Database insert raises an exception
    # --------------------------------------------------

    def test_d1_sqlite_insert_failure_then_resume(self):
        run_id = self.create_run()

        # Inject a DB write failure at the actual repository
        # insertion point, after the importer has copied the PDF.
        with patch.object(
            DocumentRepository,
            "add",
            side_effect=sqlite3.OperationalError(
                "Simulated SQLite write failure"
            ),
        ):
            first = self.download(run_id)

        # The original arXiv collection must remain successful.
        self.assertEqual(first["status"], "complete")

        failures = first["library_registration"]["failed"]

        self.assertEqual(len(failures), 1)
        self.assertEqual(
            failures[0]["error_type"],
            "OperationalError",
        )

        # No document was committed.
        self.assertEqual(len(self.app.list_documents()), 0)

        original = self.original_pdf(run_id)

        self.assertTrue(original.is_file())
        self.assertEqual(original.read_bytes(), self.pdf_data)

        # Any newly created import folder must be cleaned up.
        documents_dir = self.library / "documents"

        if documents_dir.exists():
            self.assertEqual(
                list(documents_dir.iterdir()),
                [],
            )

        # Retry after removing the injected database error.
        calls = []
        recovered = self.resume(run_id, calls)

        self.assertEqual(recovered["status"], "complete")
        self.assertEqual(
            len(recovered["library_registration"]["imported"]),
            1,
        )
        self.assertEqual(
            len(recovered["library_registration"]["failed"]),
            0,
        )

        # The original PDF is already cached.
        self.assertEqual(calls, [])
        self.assertEqual(len(self.app.list_documents()), 1)
        self.assertEqual(original.read_bytes(), self.pdf_data)

    # --------------------------------------------------
    # D2: Real SQLite exclusive lock
    # --------------------------------------------------

    
    def test_d2_database_lock_then_resume(self):
        run_id = self.create_run()

        # Initialize an empty, valid Document library.
        with DocumentRepository(self.library):
            pass

        db_path = self.library / "library.sqlite3"

        # Save the real sqlite3.connect BEFORE patching.
        # Otherwise our wrapper would call itself recursively.
        original_connect = sqlite3.connect

        def short_timeout_connect(*args, **kwargs):
            # Apply a short timeout only during this test.
            kwargs["timeout"] = 0.1
            return original_connect(*args, **kwargs)

        # Open a second SQLite connection and acquire
        # an exclusive database lock.
        #
        # closing() is important on Windows:
        # the sqlite3 connection context manager alone
        # does not close the connection.
        with closing(original_connect(db_path)) as blocker:
            blocker.execute("BEGIN EXCLUSIVE")

            try:
                # Patch only the connect function.
                # Keep sqlite3.Row, sqlite3.IntegrityError,
                # and all other sqlite3 attributes intact.
                with patch(
                    "PapersWithYou.documents.repository.sqlite3.connect",
                    side_effect=short_timeout_connect,
                ):
                    first = self.download(run_id)

            finally:
                blocker.rollback()

        # The arXiv PDF download must still succeed.
        self.assertEqual(first["status"], "complete")

        failures = first["library_registration"]["failed"]

        self.assertEqual(len(failures), 1)

        self.assertEqual(
            failures[0]["error_type"],
            "OperationalError",
        )

        # Repository initialization failed before
        # registering an individual paper.
        self.assertIsNone(failures[0]["paper_key"])

        # The original PDF must remain intact.
        original = self.original_pdf(run_id)

        self.assertTrue(original.is_file())
        self.assertEqual(
            original.read_bytes(),
            self.pdf_data,
        )

        # No Document should have been registered.
        self.assertEqual(
            len(self.app.list_documents()),
            0,
        )

        # After the exclusive lock is released,
        # retry registration using the cached PDF.
        calls = []
        recovered = self.resume(run_id, calls)

        self.assertEqual(
            recovered["status"],
            "complete",
        )

        self.assertEqual(
            len(recovered["library_registration"]["imported"]),
            1,
        )

        self.assertEqual(
            len(recovered["library_registration"]["failed"]),
            0,
        )

        # Resume must not download the PDF again.
        self.assertEqual(calls, [])

        # Exactly one Document is registered.
        self.assertEqual(
            len(self.app.list_documents()),
            1,
        )

        # Original PDF remains unchanged.
        self.assertEqual(
            original.read_bytes(),
            self.pdf_data,
        )


    # --------------------------------------------------
    # D3: Soft-deleted document must be restored, not
    # duplicated or assigned a new ID
    # --------------------------------------------------

    def test_d3_deleted_document_restores_same_id(self):
        run_id = self.create_run()

        first = self.download(run_id)

        self.assertEqual(first["status"], "complete")
        self.assertEqual(
            len(first["library_registration"]["imported"]),
            1,
        )

        before = self.app.list_documents()

        self.assertEqual(len(before), 1)

        document = before[0]
        document_id = document["document_id"]

        managed = (
            self.library / document["file"]["stored_path"]
        )

        original_bytes = managed.read_bytes()

        # Logically delete the document.
        self.assertTrue(
            self.app.delete_document(document_id)
        )

        # It disappears from the normal document listing.
        self.assertEqual(self.app.list_documents(), [])

        # But the original managed PDF must still exist.
        self.assertEqual(
            managed.read_bytes(),
            original_bytes,
        )

        # Resume registration of the same paper.
        restored = self.resume(run_id)

        self.assertEqual(restored["status"], "complete")
        self.assertEqual(
            len(restored["library_registration"]["restored"]),
            1,
        )

        restored_id = (
            restored["library_registration"]["restored"][0]
            ["document_id"]
        )

        self.assertEqual(restored_id, document_id)

        after = self.app.list_documents()

        self.assertEqual(len(after), 1)
        self.assertEqual(
            after[0]["document_id"],
            document_id,
        )

        self.assertEqual(
            managed.read_bytes(),
            original_bytes,
        )

        # One more resume should report a duplicate,
        # without creating another document.
        again = self.resume(run_id)

        self.assertEqual(
            len(again["library_registration"]["duplicate"]),
            1,
        )
        self.assertEqual(len(self.app.list_documents()), 1)


if __name__ == "__main__":
    unittest.main()
