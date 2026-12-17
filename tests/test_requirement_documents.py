
"""Foundation-4B: Requirement document reference tests."""

import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import DocumentRepository
from PapersWithYou.projects.repository import ProjectRepository


class RequirementDocumentTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name) / "library"

        self.repo = DocumentRepository(self.root)
        self.addCleanup(self.repo.close)

        self.projects = ProjectRepository(self.repo)

        self.pid = self.projects.create_project(
            "운영체제 학습"
        )

        self.rid = self.projects.create_requirement(
            self.pid,
            "프로세스 관리",
        )

        self.doc = Document.new(
            "process.pdf",
            "a" * 64,
            100,
        )

        self.repo.add(self.doc)

        self.family = self.repo.get_version_info(
            self.doc.document_id
        )["family_id"]

        self.projects.add_document(
            self.pid,
            self.doc.document_id,
        )

    def _link(self):
        return self.projects.add_requirement_document(
            self.pid,
            self.rid,
            self.family,
        )

    def _references(self):
        return self.projects.list_requirement_documents(
            self.pid,
            self.rid,
        )

    def test_add_and_list(self):
        self.assertEqual(self._references(), [])

        result = self._link()

        self.assertEqual(
            result["requirement_id"],
            self.rid,
        )

        refs = self._references()

        self.assertEqual(len(refs), 1)
        self.assertEqual(
            refs[0]["family_id"],
            self.family,
        )
        self.assertEqual(
            refs[0]["document_id"],
            self.doc.document_id,
        )
        self.assertEqual(refs[0]["mode"], "auto")

    def test_many_to_many_references(self):
        self._link()

        other_rid = self.projects.create_requirement(
            self.pid,
            "스레드 관리",
        )

        self.projects.add_requirement_document(
            self.pid,
            other_rid,
            self.family,
        )

        other_doc = Document.new(
            "thread.pdf",
            "b" * 64,
            120,
        )

        self.repo.add(other_doc)

        other_ref = self.projects.add_document(
            self.pid,
            other_doc.document_id,
        )

        self.projects.add_requirement_document(
            self.pid,
            self.rid,
            other_ref["family_id"],
        )

        self.assertEqual(
            len(self._references()),
            2,
        )

        self.assertEqual(
            len(
                self.projects.list_requirement_documents(
                    self.pid,
                    other_rid,
                )
            ),
            1,
        )

    def test_duplicate_reference_rejected(self):
        self._link()

        with self.assertRaises(ValueError):
            self._link()

        self.assertEqual(
            len(self._references()),
            1,
        )

    def test_project_isolation(self):
        other_pid = self.projects.create_project(
            "다른 프로젝트"
        )

        other_rid = self.projects.create_requirement(
            other_pid,
            "다른 요구사항",
        )

        with self.assertRaises(KeyError):
            self.projects.add_requirement_document(
                other_pid,
                self.rid,
                self.family,
            )

        # The document is not linked to other_pid.
        with self.assertRaises(KeyError):
            self.projects.add_requirement_document(
                other_pid,
                other_rid,
                self.family,
            )

        with self.assertRaises(KeyError):
            self.projects.list_requirement_documents(
                other_pid,
                self.rid,
            )

        self.assertEqual(self._references(), [])

    def test_database_foreign_keys_enforce_isolation(self):
        other_pid = self.projects.create_project(
            "다른 프로젝트"
        )

        other_rid = self.projects.create_requirement(
            other_pid,
            "다른 요구사항",
        )

        sql = """
            INSERT INTO requirement_documents (
                project_id,
                requirement_id,
                family_id,
                created_at
            )
            VALUES (?, ?, ?, ?)
        """

        invalid_rows = [
            (
                self.pid,
                other_rid,
                self.family,
                "2026-12-17",
            ),
            (
                other_pid,
                other_rid,
                self.family,
                "2026-12-17",
            ),
        ]

        for values in invalid_rows:
            with self.subTest(values=values):
                with self.assertRaises(
                    sqlite3.IntegrityError
                ):
                    with self.repo.conn:
                        self.repo.conn.execute(
                            sql,
                            values,
                        )

        self.assertEqual(self._references(), [])

    def test_reference_follows_project_version_policy(self):
        self._link()

        v2 = Document.new(
            "process-v2.pdf",
            "b" * 64,
            120,
        )

        self.repo.add(
            v2,
            parent_document_id=self.doc.document_id,
        )

        self.assertEqual(
            self._references()[0]["document_id"],
            v2.document_id,
        )

        self.projects.pin_document(
            self.pid,
            self.family,
        )

        v3 = Document.new(
            "process-v3.pdf",
            "c" * 64,
            140,
        )

        self.repo.add(
            v3,
            parent_document_id=v2.document_id,
        )

        ref = self._references()[0]

        self.assertEqual(ref["mode"], "pinned")
        self.assertEqual(
            ref["document_id"],
            v2.document_id,
        )

        self.projects.select_version(
            self.pid,
            self.family,
            self.doc.document_id,
        )

        ref = self._references()[0]

        self.assertEqual(ref["mode"], "manual")
        self.assertEqual(
            ref["document_id"],
            self.doc.document_id,
        )

        self.projects.pin_document(
            self.pid,
            self.family,
        )

        self.projects.unpin_document(
            self.pid,
            self.family,
        )

        ref = self._references()[0]

        self.assertEqual(ref["mode"], "auto")
        self.assertEqual(
            ref["document_id"],
            v3.document_id,
        )

    def test_unlink_preserves_document_and_other_references(self):
        self._link()

        other_rid = self.projects.create_requirement(
            self.pid,
            "다른 학습 목표",
        )

        self.projects.add_requirement_document(
            self.pid,
            other_rid,
            self.family,
        )

        self.projects.remove_requirement_document(
            self.pid,
            self.rid,
            self.family,
        )

        self.assertEqual(self._references(), [])

        self.assertEqual(
            len(
                self.projects.list_requirement_documents(
                    self.pid,
                    other_rid,
                )
            ),
            1,
        )

        self.assertEqual(
            len(
                self.projects.list_document_references(
                    self.pid
                )
            ),
            1,
        )

        self.assertIsNotNone(
            self.repo.get(self.doc.document_id)
        )

        with self.assertRaises(KeyError):
            self.projects.remove_requirement_document(
                self.pid,
                self.rid,
                self.family,
            )

    def test_project_unlink_is_protected(self):
        self._link()

        with self.assertRaises(ValueError):
            self.projects.remove_document(
                self.pid,
                self.family,
            )

        # Archived requirements retain their references.
        self.projects.update_requirement(
            self.pid,
            self.rid,
            status="archived",
        )

        self.assertEqual(
            len(self._references()),
            1,
        )

        with self.assertRaises(ValueError):
            self.projects.remove_document(
                self.pid,
                self.family,
            )

        self.projects.update_requirement(
            self.pid,
            self.rid,
            status="todo",
        )

        self.projects.remove_requirement_document(
            self.pid,
            self.rid,
            self.family,
        )

        self.projects.remove_document(
            self.pid,
            self.family,
        )

        self.assertEqual(
            self.projects.list_document_references(
                self.pid
            ),
            [],
        )

        self.assertIsNotNone(
            self.repo.get(self.doc.document_id)
        )

    def test_archived_and_completed_are_read_only(self):
        self._link()

        self.projects.update_requirement(
            self.pid,
            self.rid,
            status="archived",
        )

        with self.assertRaises(ValueError):
            self._link()

        with self.assertRaises(ValueError):
            self.projects.remove_requirement_document(
                self.pid,
                self.rid,
                self.family,
            )

        self.projects.update_requirement(
            self.pid,
            self.rid,
            status="todo",
        )

        self.projects.complete_project(
            self.pid
        )

        with self.assertRaises(ValueError):
            self._link()

        with self.assertRaises(ValueError):
            self.projects.remove_requirement_document(
                self.pid,
                self.rid,
                self.family,
            )

        self.assertEqual(
            len(self._references()),
            1,
        )

    def test_deleted_document_reference(self):
        self.repo.soft_delete(
            self.doc.document_id
        )

        with self.assertRaises(ValueError):
            self._link()

        self.repo.restore(
            self.doc.document_id
        )

        self._link()

        self.repo.soft_delete(
            self.doc.document_id
        )

        ref = self._references()[0]

        self.assertTrue(ref["is_deleted"])

        self.assertFalse(
            ref["available_in_library"]
        )

        self.repo.restore(
            self.doc.document_id
        )

        self.assertTrue(
            self._references()[0][
                "available_in_library"
            ]
        )

    def test_application_api_and_audit(self):
        app = PapersWithYouApp(
            library_root=self.root,
        )

        app.add_requirement_document(
            self.pid,
            self.rid,
            self.family,
        )

        refs = app.list_requirement_documents(
            self.pid,
            self.rid,
        )

        self.assertEqual(len(refs), 1)

        added = app.list_project_events(
            self.pid
        )[0]

        self.assertEqual(
            added["action"],
            "requirement.document_added",
        )

        self.assertEqual(
            added["details"]["document_id"],
            self.doc.document_id,
        )

        app.remove_requirement_document(
            self.pid,
            self.rid,
            self.family,
        )

        self.assertEqual(
            app.list_requirement_documents(
                self.pid,
                self.rid,
            ),
            [],
        )

        removed = app.list_project_events(
            self.pid
        )[0]

        self.assertEqual(
            removed["action"],
            "requirement.document_removed",
        )

    def test_v5_to_v6_migration(self):
        legacy_root = (
            Path(self.temp.name) / "legacy"
        )

        with DocumentRepository(legacy_root) as repo:
            projects = ProjectRepository(repo)

            doc = Document.new(
                "legacy.pdf",
                "d" * 64,
                100,
            )

            repo.add(doc)

            pid = projects.create_project(
                "기존 프로젝트"
            )

            rid = projects.create_requirement(
                pid,
                "기존 요구사항",
            )

            ref = projects.add_document(
                pid,
                doc.document_id,
            )

        db_path = legacy_root / "library.sqlite3"

        # Reconstruct a v5 database.
        with closing(
            sqlite3.connect(db_path)
        ) as db, db:
            db.execute(
                "DROP TABLE requirement_documents"
            )

            db.execute(
                "DROP INDEX idx_project_requirements_identity"
            )

            db.execute(
                "PRAGMA user_version = 5"
            )

        with DocumentRepository(legacy_root) as repo:
            version = repo.conn.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

            self.assertEqual(version, 6)

            projects = ProjectRepository(repo)

            self.assertEqual(
                projects.get_requirement(
                    pid,
                    rid,
                )["title"],
                "기존 요구사항",
            )

            self.assertIsNotNone(
                repo.get(doc.document_id)
            )

            projects.add_requirement_document(
                pid,
                rid,
                ref["family_id"],
            )

            self.assertEqual(
                len(
                    projects.list_requirement_documents(
                        pid,
                        rid,
                    )
                ),
                1,
            )

            self.assertEqual(
                repo.conn.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall(),
                [],
            )


if __name__ == "__main__":
    unittest.main()
