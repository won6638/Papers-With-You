
"""Tests for read-only discovery of legacy arXiv downloads."""

from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
import unittest

from pypdf import PdfWriter

from PapersWithYou.model import Paper
from PapersWithYou.documents.legacy import (
    scan_legacy_downloads,
)


class LegacyScanTests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()

        self.db_path = self.downloads / "state.sqlite3"

        self.paper = Paper(
            provider="arxiv",
            paper_id="2601.00001",
            version="v1",
            title="Example Paper",
            authors=["Alice"],
            abstract="Abstract",
            categories=["cs.AI"],
            published="2026-01-01",
            updated="2026-01-02",
            landing_url="https://arxiv.org/abs/2601.00001v1",
            pdf_url="https://arxiv.org/pdf/2601.00001v1",
        )

        self.paper_dir = (
            self.downloads / "papers" / self.paper.stem
        )
        self.paper_dir.mkdir(parents=True)

        self.pdf = self.paper_dir / "paper.pdf"

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(self.pdf)

        self.file_hash = sha256(
            self.pdf.read_bytes()
        ).hexdigest()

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

    def update_artifact(self, column, value):
        allowed = {
            "path", "sha256", "bytes"
        }
        self.assertIn(column, allowed)

        with closing(sqlite3.connect(self.db_path)) as db:
            db.execute(
                f"UPDATE artifacts SET {column} = ?",
                (value,),
            )
            db.commit()

    def test_valid_candidate(self):
        result = scan_legacy_downloads(self.downloads)

        self.assertEqual(
            len(result["candidates"]),
            1,
        )
        self.assertEqual(
            len(result["skipped"]),
            0,
        )
        self.assertEqual(
            result["candidates"][0]["paper_key"],
            self.paper.key,
        )
        self.assertEqual(
            result["candidates"][0]["status"],
            "pending_validation",
        )

    def test_search_only_paper_not_imported(self):
        other = replace(
            self.paper,
            paper_id="2601.00002",
            title="Search Only",
            landing_url="https://arxiv.org/abs/2601.00002v1",
            pdf_url="https://arxiv.org/pdf/2601.00002v1",
        )

        with closing(sqlite3.connect(self.db_path)) as db:
            db.execute(
                "INSERT INTO papers VALUES (?, ?)",
                (
                    other.key,
                    json.dumps(other.data()),
                ),
            )
            db.commit()

        result = scan_legacy_downloads(self.downloads)

        self.assertEqual(
            len(result["candidates"]),
            1,
        )

    def test_missing_file_is_skipped(self):
        self.pdf.unlink()

        result = scan_legacy_downloads(self.downloads)

        self.assertEqual(
            len(result["candidates"]),
            0,
        )
        self.assertEqual(
            len(result["skipped"]),
            1,
        )

    def test_unsafe_path_is_skipped(self):
        self.update_artifact(
            "path",
            "../../private.pdf",
        )

        result = scan_legacy_downloads(self.downloads)

        self.assertEqual(
            len(result["candidates"]),
            0,
        )
        self.assertEqual(
            len(result["skipped"]),
            1,
        )

    def test_changed_file_size_is_skipped(self):
        with self.pdf.open("ab") as stream:
            stream.write(b"changed")

        result = scan_legacy_downloads(self.downloads)

        self.assertEqual(
            len(result["candidates"]),
            0,
        )
        self.assertEqual(
            len(result["skipped"]),
            1,
        )

    def test_mismatched_metadata_is_skipped(self):
        metadata = {
            "provider": "arxiv",
            "paper_id": "9999.99999",
            "version": "v1",
            "file": {
                "sha256": self.file_hash,
            },
        }

        (self.paper_dir / "metadata.json").write_text(
            json.dumps(metadata),
            encoding="utf-8",
        )

        result = scan_legacy_downloads(self.downloads)

        self.assertEqual(
            len(result["candidates"]),
            0,
        )
        self.assertEqual(
            len(result["skipped"]),
            1,
        )

    def test_preview_does_not_modify_database(self):
        before = sha256(
            self.db_path.read_bytes()
        ).hexdigest()

        scan_legacy_downloads(self.downloads)

        after = sha256(
            self.db_path.read_bytes()
        ).hexdigest()

        self.assertEqual(before, after)

        self.assertFalse(
            (self.root / "library").exists()
        )

    def test_missing_database_not_created(self):
        self.db_path.unlink()

        with self.assertRaises(FileNotFoundError):
            scan_legacy_downloads(self.downloads)

        self.assertFalse(
            self.db_path.exists()
        )


if __name__ == "__main__":
    unittest.main()
