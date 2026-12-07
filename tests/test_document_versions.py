
"""Foundation-2A: document family and version tests."""

import json
import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import (
    DocumentRepository,
    DuplicateDocumentError,
)


class DocumentVersionTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name) / "library"

        self.repo = DocumentRepository(self.root)
        self.addCleanup(self.repo.close)

        self.v1 = Document.new(
            "design.pdf",
            "a" * 64,
            100,
        )

        self.repo.add(self.v1)

    def make_v2(self):
        return Document.new(
            "design_modified.pdf",
            "b" * 64,
            120,
        )

    def test_new_document_starts_at_v1(self):
        info = self.repo.get_version_info(
            self.v1.document_id
        )

        self.assertEqual(info["version_number"], 1)
        self.assertTrue(
            info["family_id"].startswith("fam-")
        )
        self.assertIsNone(
            info["parent_document_id"]
        )

    def test_register_v2_and_keep_v1(self):
        v2 = self.make_v2()

        self.repo.add(
            v2,
            parent_document_id=self.v1.document_id,
            change_note="설계 수정",
        )

        versions = self.repo.list_document_versions(
            self.v1.document_id
        )

        self.assertEqual(len(versions), 2)

        self.assertEqual(
            [v["version_number"] for v in versions],
            [1, 2],
        )

        self.assertEqual(
            versions[1]["parent_document_id"],
            self.v1.document_id,
        )

        self.assertEqual(
            versions[0]["family_id"],
            versions[1]["family_id"],
        )

        self.assertEqual(
            self.repo.get(self.v1.document_id)
            .file.sha256,
            "a" * 64,
        )

    def test_reject_revision_of_old_version(self):
        v2 = self.make_v2()

        self.repo.add(
            v2,
            parent_document_id=self.v1.document_id,
        )

        v3 = Document.new(
            "another.pdf",
            "c" * 64,
            150,
        )

        with self.assertRaises(ValueError):
            self.repo.add(
                v3,
                parent_document_id=self.v1.document_id,
            )

        self.assertEqual(
            len(self.repo.list_document_versions(
                self.v1.document_id
            )),
            2,
        )

    def test_duplicate_sha_does_not_create_version(self):
        duplicate = Document.new(
            "duplicate.pdf",
            "a" * 64,
            100,
        )

        with self.assertRaises(DuplicateDocumentError):
            self.repo.add(
                duplicate,
                parent_document_id=self.v1.document_id,
            )

        self.assertEqual(
            len(self.repo.list_document_versions(
                self.v1.document_id
            )),
            1,
        )

    def test_application_version_api(self):
        app = PapersWithYouApp(
            library_root=self.root
        )

        info = app.get_document_version_info(
            self.v1.document_id
        )

        self.assertEqual(info["version_number"], 1)

        self.assertEqual(
            len(app.list_document_versions(
                self.v1.document_id
            )),
            1,
        )

    def test_v2_migration_preserves_document_and_collections(self):
        legacy_root = Path(self.temp.name) / "legacy"
        legacy_root.mkdir()

        path = legacy_root / "library.sqlite3"

        legacy = Document.new(
            "old.pdf",
            "c" * 64,
            200,
            document_type="research_paper",
        )

        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""
                CREATE TABLE documents (
                    document_id TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL UNIQUE,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deleted_at TEXT
                )
            """)

            db.execute("""
                CREATE TABLE collections (
                    collection_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    rule_type TEXT,
                    rule_tag TEXT,
                    is_system INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
            """)

            db.execute("""
                INSERT INTO documents
                (
                    document_id, sha256, payload_json,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                legacy.document_id,
                legacy.file.sha256,
                json.dumps(legacy.to_dict()),
                "2026-01-01",
                "2026-01-01",
            ))

            db.execute("""
                INSERT INTO collections
                (collection_id, name, is_system, created_at)
                VALUES ('col-old', '기존 컬렉션', 0, '2026-01-01')
            """)

            db.execute("PRAGMA user_version = 2")

        with DocumentRepository(legacy_root) as upgraded:
            version = upgraded.conn.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

            self.assertEqual(version, 4)

            self.assertIsNotNone(
                upgraded.get(legacy.document_id)
            )

            info = upgraded.get_version_info(
                legacy.document_id
            )

            self.assertEqual(info["version_number"], 1)

            collection = upgraded.conn.execute(
                "SELECT name FROM collections "
                "WHERE collection_id = 'col-old'"
            ).fetchone()

            self.assertEqual(
                collection["name"],
                "기존 컬렉션",
            )


if __name__ == "__main__":
    unittest.main()
