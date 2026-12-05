
"""Tests for batch importing legacy arXiv downloads."""

from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
import unittest

from pypdf import PdfWriter

from PapersWithYou.model import Paper
from PapersWithYou.documents.legacy_batch import (
    run_legacy_import,
)
from PapersWithYou.documents.repository import DocumentRepository


class LegacyBatchTests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()

        self.library = self.root / "library"
        self.db_path = self.downloads / "state.sqlite3"

        self.paper = Paper(
            provider="arxiv",
            paper_id="2601.00001",
            version="v1",
            title="Batch Test Paper",
            authors=["Alice"],
            abstract="Batch import test",
            categories=["cs.AI"],
            published="2026-01-01",
            updated="2026-01-02",
            landing_url="https://arxiv.org/abs/2601.00001v1",
            pdf_url="https://arxiv.org/pdf/2601.00001v1",
        )

        paper_dir = (
            self.downloads / "papers" / self.paper.stem
        )
        paper_dir.mkdir(parents=True)

        self.pdf = paper_dir / "paper.pdf"

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(self.pdf)

        self.file_hash = sha256(
            self.pdf.read_bytes()
        ).hexdigest()

        legacy_data = {
            **self.paper.data(),
            "schema_version": 1,
            "file": {
                "name": "paper.pdf",
                "sha256": self.file_hash,
                "bytes": self.pdf.stat().st_size,
                "pages": 1,
            },
        }

        self.metadata_bytes = json.dumps(
            legacy_data,
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8")

        (paper_dir / "metadata.json").write_bytes(
            self.metadata_bytes
        )

        with closing(sqlite3.connect(self.db_path)) as db:
            db.execute("""
                CREATE TABLE papers (
                    key TEXT PRIMARY KEY,
                    metadata TEXT NOT NULL
                )
            """)

            db.execute("""
                CREATE TABLE artifacts (
                    key TEXT PRIMARY KEY,
                    path TEXT,
                    sha256 TEXT,
                    bytes INTEGER
                )
            """)

            db.execute("PRAGMA user_version = 1")

            db.execute(
                "INSERT INTO papers VALUES (?, ?)",
                (
                    self.paper.key,
                    json.dumps(self.paper.data()),
                ),
            )

            db.execute(
                "INSERT INTO artifacts VALUES (?, ?, ?, ?)",
                (
                    self.paper.key,
                    f"papers/{self.paper.stem}/paper.pdf",
                    self.file_hash,
                    self.pdf.stat().st_size,
                ),
            )

            db.commit()

    def run_batch(self, *, execute):
        return run_legacy_import(
            self.downloads,
            execute=execute,
            library_root=self.library,
        )

    def test_preview_does_not_create_library(self):
        report = self.run_batch(execute=False)

        self.assertEqual(report["candidate_count"], 1)
        self.assertEqual(report["mode"], "preview")
        self.assertFalse(self.library.exists())

    def test_import_and_preserve_legacy_metadata(self):
        before = self.pdf.read_bytes()

        report = self.run_batch(execute=True)

        # test_import_and_preserve_legacy_metadata()
        self.assertEqual(
            len(report["imported"]),
            1,
            msg=f"Batch import failed: {report}",
        )
        self.assertEqual(len(report["failed"]), 0)

        document_id = report["imported"][0]["document_id"]

        with DocumentRepository(self.library) as repo:
            document = repo.get(document_id)
            stored = self.library / document.file.stored_path

            self.assertTrue(stored.is_file())
            self.assertEqual(stored.read_bytes(), before)
            self.assertEqual(
                document.file.sha256,
                self.file_hash,
            )

            snapshot = stored.parent / "legacy_metadata.json"

            self.assertEqual(
                snapshot.read_bytes(),
                self.metadata_bytes,
            )

        self.assertEqual(self.pdf.read_bytes(), before)

    def test_second_run_is_duplicate(self):
        first = self.run_batch(execute=True)
        second = self.run_batch(execute=True)

        
        # test_second_run_is_duplicate()
        self.assertEqual(
            len(first["imported"]),
            1,
            msg=f"First import failed: {first}",
        )

        self.assertEqual(len(second["duplicate"]), 1)

        self.assertEqual(
            first["imported"][0]["document_id"],
            second["duplicate"][0]["document_id"],
        )

        with DocumentRepository(self.library) as repo:
            self.assertEqual(
                len(repo.list_documents()),
                1,
            )

    def test_database_hash_mismatch_is_rejected(self):
        # Remove optional metadata so the scanner sees a candidate.
        (self.pdf.parent / "metadata.json").unlink()

        with closing(sqlite3.connect(self.db_path)) as db:
            db.execute(
                "UPDATE artifacts SET sha256 = ?",
                ("b" * 64,),
            )
            db.commit()

        report = self.run_batch(execute=True)

        self.assertEqual(report["candidate_count"], 1)
        self.assertEqual(len(report["failed"]), 1)
        self.assertEqual(len(report["imported"]), 0)

    def test_invalid_pdf_is_reported(self):
        original_size = self.pdf.stat().st_size

        # Keep the size unchanged to pass the preview size check.
        self.pdf.write_bytes(b"x" * original_size)

        report = self.run_batch(execute=True)

        self.assertEqual(report["candidate_count"], 1)
        self.assertEqual(len(report["failed"]), 1)
        self.assertEqual(len(report["imported"]), 0)

    def test_unfinished_import_blocks_batch(self):
        unfinished = (
            self.library / "documents" / ".import-doc-abandoned"
        )
        unfinished.mkdir(parents=True)

        report = self.run_batch(execute=True)

        self.assertTrue(report["blocked"])
        self.assertEqual(len(report["unfinished"]), 1)
        self.assertEqual(len(report["imported"]), 0)
        self.assertTrue(unfinished.is_dir())

    def test_unsafe_legacy_path_is_skipped(self):
        with closing(sqlite3.connect(self.db_path)) as db:
            db.execute(
                "UPDATE artifacts SET path = ?",
                ("../../outside.pdf",),
            )
            db.commit()

        report = self.run_batch(execute=True)

        self.assertEqual(report["candidate_count"], 0)
        self.assertEqual(len(report["skipped"]), 1)
        self.assertFalse(self.library.exists())


if __name__ == "__main__":
    unittest.main()
