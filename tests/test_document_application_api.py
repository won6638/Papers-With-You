
"""Offline tests for the Document Application API."""

import json
import unittest

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import DocumentRepository
from PapersWithYou.documents.settings import set_library_root


class DocumentApplicationAPITests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.library = self.root / "library"

        self.app = PapersWithYouApp(
            app_dir=self.root,
            library_root=self.library,
        )

    def add_document(self, library=None):
        target = library or self.library

        document = Document.new(
            "example.pdf",
            "a" * 64,
            128,
            title="Example Document",
        )

        with DocumentRepository(target) as repo:
            repo.add(document)

        return document

    def test_empty_reads_do_not_create_database(self):
        self.assertEqual(
            self.app.list_documents(),
            [],
        )

        self.assertIsNone(
            self.app.get_document("doc-missing")
        )

        self.assertFalse(
            self.app.delete_document("doc-missing")
        )

        self.assertFalse(
            self.app.restore_document("doc-missing")
        )

        with self.assertRaises(KeyError):
            self.app.update_document_metadata(
                "doc-missing",
                "title",
                "Changed",
            )

        self.assertFalse(self.library.exists())

    def test_get_and_list_documents(self):
        document = self.add_document()

        results = self.app.list_documents()

        self.assertEqual(len(results), 1)

        self.assertEqual(
            results[0]["document_id"],
            document.document_id,
        )

        result = self.app.get_document(
            document.document_id
        )

        self.assertEqual(
            result["metadata"]["title"],
            "Example Document",
        )

        self.assertEqual(
            result["file"]["sha256"],
            "a" * 64,
        )

        json.dumps(result, ensure_ascii=False)

    def test_invalid_list_limit(self):
        for limit in (0, 1001, True, "10"):
            with self.subTest(limit=limit):
                with self.assertRaises(ValueError):
                    self.app.list_documents(
                        limit=limit
                    )

        self.assertFalse(self.library.exists())

    def test_user_metadata_override_is_protected(self):
        document = self.add_document()

        changed = self.app.update_document_metadata(
            document.document_id,
            "title",
            "My Corrected Title",
            method="user",
            evidence="Manual correction",
        )

        self.assertTrue(changed)

        # A later automatic provider update must not overwrite it.
        changed = self.app.update_document_metadata(
            document.document_id,
            "title",
            "Automatic Title",
            method="provider",
        )

        self.assertFalse(changed)

        result = self.app.get_document(
            document.document_id
        )

        self.assertEqual(
            result["metadata"]["title"],
            "My Corrected Title",
        )

        self.assertEqual(
            result["provenance"]["title"]["method"],
            "user",
        )

    def test_soft_delete_and_restore(self):
        document = self.add_document()
        document_id = document.document_id

        self.assertTrue(
            self.app.delete_document(document_id)
        )

        self.assertFalse(
            self.app.delete_document(document_id)
        )

        self.assertIsNone(
            self.app.get_document(document_id)
        )

        self.assertEqual(
            self.app.list_documents(),
            [],
        )

        deleted = self.app.get_document(
            document_id,
            include_deleted=True,
        )

        self.assertIsNotNone(deleted)

        self.assertEqual(
            len(self.app.list_documents(
                include_deleted=True
            )),
            1,
        )

        self.assertTrue(
            self.app.restore_document(document_id)
        )

        self.assertFalse(
            self.app.restore_document(document_id)
        )

        self.assertIsNotNone(
            self.app.get_document(document_id)
        )

    def test_soft_delete_preserves_original_file(self):
        content = b"Original document content"

        document = Document.new(
            "example.pdf",
            sha256(content).hexdigest(),
            len(content),
        )

        target = (
            self.library / document.file.stored_path
        )

        target.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        target.write_bytes(content)

        with DocumentRepository(self.library) as repo:
            repo.add(document)

        self.assertTrue(
            self.app.delete_document(document.document_id)
        )

        self.assertEqual(
            target.read_bytes(),
            content,
        )

    def test_saved_settings_are_used(self):
        settings_path = (
            self.root / "config" / "settings.json"
        )

        app = PapersWithYouApp(
            app_dir=self.root,
            settings_path=settings_path,
        )

        self.assertEqual(app.list_documents(), [])

        new_library = self.root / "external_library"

        set_library_root(
            new_library,
            settings_path=settings_path,
        )

        document = self.add_document(
            library=new_library
        )

        result = app.get_document(
            document.document_id
        )

        self.assertEqual(
            result["document_id"],
            document.document_id,
        )

    def test_explicit_root_overrides_saved_settings(self):
        settings_path = (
            self.root / "config" / "settings.json"
        )

        configured = self.root / "configured_library"

        set_library_root(
            configured,
            settings_path=settings_path,
        )

        app = PapersWithYouApp(
            app_dir=self.root,
            library_root=self.library,
            settings_path=settings_path,
        )

        document = self.add_document()

        self.assertEqual(
            len(app.list_documents()),
            1,
        )

        self.assertEqual(
            app.get_document(
                document.document_id
            )["document_id"],
            document.document_id,
        )

        self.assertFalse(
            configured.joinpath(
                "library.sqlite3"
            ).exists()
        )


if __name__ == "__main__":
    unittest.main()
