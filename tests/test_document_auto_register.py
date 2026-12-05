
"""Offline integration tests for automatic document registration."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sqlite3
import unittest
from contextlib import closing

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.model import Paper, Profile
from PapersWithYou.documents.auto_register import register_arxiv_run
from scripts.real_arxiv_2e import check_metadata_snapshot

class AutoRegisterTests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.downloads = self.root / "downloads"
        self.library = self.root / "library"

        self.app = PapersWithYouApp(
            app_dir=self.root,
            library_root=self.library,
        )

        self.paper = Paper(
            provider="arxiv",
            paper_id="2601.00001",
            version="v1",
            title="Automatic Registration",
            authors=["Test Author"],
            abstract="Test abstract",
            categories=["cs.AI"],
            published="2026-01-01",
            updated="2026-01-02",
            landing_url="https://arxiv.org/abs/2601.00001v1",
            pdf_url="https://arxiv.org/pdf/2601.00001v1",
        )

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)

        stream = BytesIO()
        writer.write(stream)
        self.pdf_data = stream.getvalue()

    def fake_client(self):
        data = self.pdf_data

        class FakeClient:
            def __init__(self, callback, contact):
                self.bytes_received = 0
                self.total_limit = 0

            def fetch(self, url, path, limit, purpose):
                Path(path).write_bytes(data)
                self.bytes_received += len(data)

        return FakeClient

    def search_run(self):
        with (
            patch(
                "PapersWithYou.application.arxiv_search",
                return_value=([self.paper], 1),
            ),
            patch(
                "PapersWithYou.application.Client",
                self.fake_client(),
            ),
        ):
            result = self.app.search(
                Profile(categories=["cs.AI"])
            )

        return result["run_id"]

    def download_run(self, run_id):
        with patch(
            "PapersWithYou.application.Client",
            self.fake_client(),
        ):
            return self.app.download(run_id, [1])

    def resume_run(self, run_id):
        with patch(
            "PapersWithYou.application.Client",
            self.fake_client(),
        ):
            return self.app.resume(run_id)

    def test_successful_download_registers_document(self):
        run_id = self.search_run()

        self.assertFalse(self.library.exists())

        result = self.download_run(run_id)

        self.assertEqual(result["status"], "complete")
        self.assertEqual(
            len(result["library_registration"]["imported"]),
            1,
            msg=str(result["library_registration"]),
        )

        documents = self.app.list_documents()
        self.assertEqual(len(documents), 1)

        stored = self.library / documents[0]["file"]["stored_path"]

        self.assertEqual(stored.read_bytes(), self.pdf_data)
        self.assertTrue(
            (stored.parent / "legacy_metadata.json").is_file()
        )

    def test_resume_does_not_duplicate_document(self):
        run_id = self.search_run()

        first = self.download_run(run_id)
        second = self.resume_run(run_id)

        self.assertEqual(
            len(first["library_registration"]["imported"]),
            1,
        )
        self.assertEqual(
            len(second["library_registration"]["duplicate"]),
            1,
            msg=str(second["library_registration"]),
        )
        self.assertEqual(len(self.app.list_documents()), 1)

    def test_library_failure_does_not_undo_download(self):
        run_id = self.search_run()

        with patch(
            "PapersWithYou.documents.auto_register.import_arxiv_pdf",
            side_effect=RuntimeError("Simulated library error"),
        ):
            result = self.download_run(run_id)

        self.assertEqual(result["status"], "complete")
        self.assertEqual(
            len(result["library_registration"]["failed"]),
            1,
        )

        # The original download is still valid.
        jobs = self.app.get_run(run_id)["jobs"]

        self.assertTrue(Path(jobs[0]["pdf_path"]).is_file())

        # A later resume can retry registration.
        retry = self.resume_run(run_id)

        self.assertEqual(
            len(retry["library_registration"]["imported"]),
            1,
            msg=str(retry["library_registration"]),
        )

    def test_no_successful_artifact_creates_no_library(self):
        run_id = self.search_run()

        with (
            patch(
                "PapersWithYou.application.Client",
                self.fake_client(),
            ),
            patch(
                "PapersWithYou.application.collect",
                return_value=0,
            ),
        ):
            result = self.app.download(run_id, [1])

        self.assertEqual(
            len(result["library_registration"]["imported"]),
            0,
        )
        self.assertFalse(self.library.exists())


    def test_windows_style_artifact_path_is_supported(self):
        run_id = self.search_run()
        self.download_run(run_id)

        db_path = self.downloads / "state.sqlite3"

        # Ensure that SQLite is explicitly closed after the update.
        with closing(sqlite3.connect(db_path)) as db:
            db.execute(
                "UPDATE artifacts "
                "SET path = REPLACE(path, '/', char(92))"
            )

            db.commit()

        result = register_arxiv_run(
            self.downloads,
            run_id,
            self.library,
        )

        self.assertEqual(
            len(result["duplicate"]),
            1,
            msg=str(result),
        )
        
    
    def test_resume_keeps_historical_metadata_snapshot(self):
        run_id = self.search_run()

        first = self.download_run(run_id)

        self.assertEqual(
            len(first["library_registration"]["imported"]),
            1,
        )

        document = self.app.list_documents()[0]

        managed = (
            self.library / document["file"]["stored_path"]
        )

        snapshot = (
            managed.parent / "legacy_metadata.json"
        )

        source = Path(
            self.app.get_run(run_id)["jobs"][0]["pdf_path"]
        )

        current_metadata = (
            source.parent / "metadata.json"
        )

        # Record the original imported snapshot bytes.
        snapshot_before = snapshot.read_bytes()

        resumed = self.resume_run(run_id)

        self.assertEqual(
            len(resumed["library_registration"]["duplicate"]),
            1,
        )

        # Revalidation must not rewrite the historical snapshot.
        self.assertEqual(
            snapshot.read_bytes(),
            snapshot_before,
        )

        # The current and historical metadata may have
        # different validation timestamps.
        check_metadata_snapshot(
            snapshot,
            current_metadata,
            expected_sha256=document["file"]["sha256"],
            expected_bytes=document["file"]["size_bytes"],
        )




if __name__ == "__main__":
    unittest.main()
