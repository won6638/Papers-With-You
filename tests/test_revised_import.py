"""Foundation-2B: real PDF version import tests."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.collection_repository import CollectionRepository
from PapersWithYou.documents.local_import import import_local_pdf
from PapersWithYou.documents.repository import (
    DocumentRepository, DuplicateDocumentError,
)
from PapersWithYou.documents.revised_import import import_revised_pdf
from PapersWithYou.net import TransferError


def write_pdf(path, width):
    writer = PdfWriter()
    writer.add_blank_page(width=width, height=200)
    writer.write(path)


class RevisedImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.library = self.root / "library"
        self.source1 = self.root / "design-v1.pdf"
        self.source2 = self.root / "design-v2.pdf"
        write_pdf(self.source1, 200)
        write_pdf(self.source2, 300)
        self.repo = DocumentRepository(self.library)
        self.addCleanup(self.repo.close)
        first = import_local_pdf(self.repo, self.source1)
        self.parent_id = first["document_id"]
        self.parent_path = Path(first["stored_path"])
        self.original_bytes = self.parent_path.read_bytes()

    def revise(self):
        return import_revised_pdf(
            self.repo,
            self.parent_id,
            self.source2,
            change_note="설계 갱신",
        )

    def assert_only_v1(self):
        self.assertEqual(
            len(self.repo.list_document_versions(self.parent_id)), 1
        )
        self.assertEqual(self.parent_path.read_bytes(), self.original_bytes)
        folders = sorted(
            p.name for p in (self.library / "documents").iterdir()
        )
        self.assertEqual(folders, [self.parent_id])

    def test_import_v2_keeps_parent_and_source(self):
        revision_bytes = self.source2.read_bytes()
        result = self.revise()
        self.assertEqual(result["version_number"], 2)
        self.assertEqual(Path(result["stored_path"]).read_bytes(), revision_bytes)
        self.assertEqual(self.source2.read_bytes(), revision_bytes)
        self.assertEqual(self.parent_path.read_bytes(), self.original_bytes)
        self.assertEqual(
            self.repo.get(result["document_id"]).metadata.title,
            self.repo.get(self.parent_id).metadata.title,
        )
        history = self.repo.list_document_versions(self.parent_id)
        self.assertEqual([row["version_number"] for row in history], [1, 2])
        self.assertEqual(history[1]["parent_document_id"], self.parent_id)
        self.assertEqual(history[1]["change_note"], "설계 갱신")

    def test_duplicate_pdf_is_rejected(self):
        with self.assertRaises(DuplicateDocumentError):
            import_revised_pdf(
                self.repo, self.parent_id, self.source1,
                change_note="같은 내용",
            )
        self.assert_only_v1()

    def test_invalid_pdf_rejected(self):
        self.source2.write_bytes(b"Not a PDF")
        with self.assertRaises(TransferError):
            self.revise()
        self.assert_only_v1()

    def test_copy_hash_mismatch_cleans_up(self):
        with patch(
            "PapersWithYou.documents.revised_import.validate_pdf",
            return_value=("f" * 64, self.source2.stat().st_size, 1),
        ):
            with self.assertRaises(ValueError):
                self.revise()
        self.assert_only_v1()

    def test_database_failure_cleans_new_files(self):
        with patch.object(
            self.repo, "add",
            side_effect=sqlite3.OperationalError("mock failure"),
        ):
            with self.assertRaises(sqlite3.OperationalError):
                self.revise()
        self.assert_only_v1()

    def test_original_integrity_required(self):
        self.parent_path.write_bytes(b"tampered")
        with self.assertRaises(RuntimeError):
            self.revise()
        self.assertEqual(
            len(self.repo.list_document_versions(self.parent_id)), 1
        )

    def test_only_latest_version_can_be_parent(self):
        self.revise()
        third = self.root / "design-v3.pdf"
        write_pdf(third, 400)
        with self.assertRaises(ValueError):
            import_revised_pdf(
                self.repo, self.parent_id, third,
                change_note="outdated base",
            )
        self.assertEqual(
            len(self.repo.list_document_versions(self.parent_id)), 2
        )

    def test_change_note_required(self):
        with self.assertRaises(ValueError):
            import_revised_pdf(
                self.repo, self.parent_id, self.source2,
                change_note="   ",
            )
        self.assert_only_v1()

    def test_collection_user_overrides_are_copied(self):
        collections = CollectionRepository(self.repo)
        chosen = collections.create_collection("설계자료")
        collections.add_document(chosen, self.parent_id)
        collections.remove_document("type:other", self.parent_id)
        result = self.revise()
        self.assertIn(
            chosen,
            collections.collections_for_document(result["document_id"]),
        )
        overrides = list(self.repo.conn.execute(
            "SELECT collection_id, decision FROM collection_overrides "
            "WHERE document_id = ?", (result["document_id"],)
        ))
        self.assertEqual(len(overrides), 2)

    def test_application_api(self):
        app = PapersWithYouApp(library_root=self.library)
        result = app.import_revised_pdf(
            self.parent_id, self.source2, change_note="API test"
        )
        self.assertEqual(result["version_number"], 2)
        self.assertEqual(
            len(app.list_document_versions(self.parent_id)), 2
        )

    def test_unfinished_import_blocks_revision(self):
        orphan = self.library / "documents" / ".import-doc-leftover"
        orphan.mkdir()
        with self.assertRaises(RuntimeError):
            self.revise()
        self.assertTrue(orphan.is_dir())
        self.assertEqual(
            len(self.repo.list_document_versions(self.parent_id)), 1
        )


if __name__ == "__main__":
    unittest.main()
