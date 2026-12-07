
"""Foundation-1: Collection repository tests."""

import json
import sqlite3
import tempfile
import unittest

from pathlib import Path

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import (
    DocumentRepository,
)
from PapersWithYou.documents.collection_repository import (
    CollectionRepository,
)
from contextlib import closing


class CollectionTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name) / "library"
        self.repo = DocumentRepository(self.root)
        self.addCleanup(self.repo.close)

        self.collections = CollectionRepository(self.repo)

        self.paper = Document.new(
            "paper.pdf",
            "a" * 64,
            100,
            document_type="research_paper",
        )

        self.local = Document.new(
            "notes.pdf",
            "b" * 64,
            200,
            document_type="unclassified",
        )

        self.repo.add(self.paper)
        self.repo.add(self.local)

    def test_default_and_unknown(self):
        self.assertIn(
            "type:research_paper",
            self.collections.collections_for_document(
                self.paper.document_id
            ),
        )

        self.assertEqual(
            self.collections.collections_for_document(
                self.local.document_id
            ),
            ["unknown"],
        )

    def test_multiple_collection_memberships(self):
        cid = self.collections.create_collection(
            "연구 자료"
        )

        self.collections.add_document(
            cid,
            self.paper.document_id,
        )

        memberships = self.collections.collections_for_document(
            self.paper.document_id
        )

        self.assertIn("type:research_paper", memberships)
        self.assertIn(cid, memberships)

    def test_exclusion_returns_to_unknown(self):
        self.collections.remove_document(
            "type:research_paper",
            self.paper.document_id,
        )

        self.assertEqual(
            self.collections.collections_for_document(
                self.paper.document_id
            ),
            ["unknown"],
        )

        self.collections.reset_override(
            "type:research_paper",
            self.paper.document_id,
        )

        self.assertIn(
            "type:research_paper",
            self.collections.collections_for_document(
                self.paper.document_id
            ),
        )

    def test_user_membership_does_not_delete_document(self):
        cid = self.collections.create_collection(
            "개인 연구노트"
        )

        self.collections.add_document(
            cid, self.local.document_id
        )

        self.assertEqual(
            self.collections.collections_for_document(
                self.local.document_id
            ),
            [cid],
        )

        self.collections.remove_document(
            cid, self.local.document_id
        )

        self.assertEqual(
            self.collections.collections_for_document(
                self.local.document_id
            ),
            ["unknown"],
        )

        self.assertIsNotNone(
            self.repo.get(self.local.document_id)
        )

        self.assertFalse(
            (self.root / "documents").exists()
        )

    def test_tag_rule_updates_dynamically(self):
        cid = self.collections.create_collection(
            "LLM 연구",
            tag="LLM",
        )

        self.assertEqual(
            self.collections.list_documents(cid),
            [],
        )

        self.repo.update_metadata(
            self.paper.document_id,
            "tags",
            ["LLM"],
            method="user",
        )

        matched = self.collections.list_documents(cid)

        self.assertEqual(len(matched), 1)
        self.assertEqual(
            matched[0].document_id,
            self.paper.document_id,
        )

        self.collections.remove_document(
            cid,
            self.paper.document_id,
        )

        self.assertEqual(
            self.collections.list_documents(cid),
            [],
        )

    def test_collection_management_and_protection(self):
        cid = self.collections.create_collection("임시")
        self.collections.rename_collection(
            cid, "새 이름"
        )
        self.collections.set_rule(
            cid,
            document_type="research_paper",
        )

        self.assertIn(
            cid,
            self.collections.collections_for_document(
                self.paper.document_id
            ),
        )

        with self.assertRaises(ValueError):
            self.collections.delete_collection(
                "type:research_paper"
            )

        self.collections.delete_collection(cid)

        self.assertNotIn(
            cid,
            self.collections.collections_for_document(
                self.paper.document_id
            ),
        )

    def test_soft_deleted_document_is_hidden(self):
        self.repo.soft_delete(self.paper.document_id)

        self.assertEqual(
            self.collections.list_documents(
                "type:research_paper"
            ),
            [],
        )

        self.repo.restore(self.paper.document_id)

        self.assertEqual(
            len(self.collections.list_documents(
                "type:research_paper"
            )),
            1,
        )

    def test_application_api(self):
        app = PapersWithYouApp(
            library_root=self.root
        )

        cid = app.create_collection("테스트")

        app.add_document_to_collection(
            cid,
            self.local.document_id,
        )

        result = app.list_collection_documents(cid)

        self.assertEqual(len(result), 1)
        self.assertEqual(
            result[0]["document_id"],
            self.local.document_id,
        )

    def test_v1_to_v4_migration_keeps_existing_documents(self):
        old_root = Path(self.temp.name) / "old_library"
        old_root.mkdir()

        db_path = old_root / "library.sqlite3"

        with closing(sqlite3.connect(db_path)) as db, db:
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

            db.execute(
                "INSERT INTO documents "
                "(document_id, sha256, payload_json, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    self.paper.document_id,
                    self.paper.file.sha256,
                    json.dumps(self.paper.to_dict()),
                    "2026-01-01",
                    "2026-01-01",
                ),
            )

            db.execute("PRAGMA user_version = 1")

        with DocumentRepository(old_root) as upgraded:
            version = upgraded.conn.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

            self.assertEqual(version, 4)

            self.assertIsNotNone(
                upgraded.get(self.paper.document_id)
            )

            collections = CollectionRepository(upgraded)

            self.assertIn(
                "type:research_paper",
                collections.collections_for_document(
                    self.paper.document_id
                ),
            )


if __name__ == "__main__":
    unittest.main()
