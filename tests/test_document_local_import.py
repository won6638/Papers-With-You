
"""GUI-4: offline local PDF import tests."""

import json
import sqlite3
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.local_import import (
    import_local_pdf,
)
from PapersWithYou.documents.repository import (
    DocumentRepository,
)
from PapersWithYou.net import TransferError


class LocalImportTests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.library = self.root / "library"
        self.source = self.root / "research_notes.pdf"

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(self.source)

        self.original_bytes = self.source.read_bytes()

        self.repo = DocumentRepository(self.library)
        self.addCleanup(self.repo.close)

    def test_import_preserves_original_and_provenance(self):
        result = import_local_pdf(
            self.repo, self.source
        )

        self.assertEqual(result["status"], "imported")

        document = self.repo.get(
            result["document_id"]
        )

        self.assertEqual(
            document.document_type,
            "unclassified",
        )
        self.assertEqual(
            document.source.kind,
            "local_import",
        )
        self.assertEqual(
            document.metadata.title,
            "research_notes",
        )
        self.assertEqual(
            document.provenance["title"]["method"],
            "filename",
        )

        stored = Path(result["stored_path"])

        self.assertEqual(
            stored.read_bytes(),
            self.original_bytes,
        )
        self.assertEqual(
            self.source.read_bytes(),
            self.original_bytes,
        )

        info = json.loads(
            (stored.parent / "source_metadata.json")
            .read_text(encoding="utf-8")
        )

        self.assertEqual(
            info["source_kind"],
            "local_import",
        )
        self.assertEqual(
            info["source_file"]["pages"],
            1,
        )

    def test_duplicate_uses_existing_document(self):
        first = import_local_pdf(
            self.repo, self.source
        )

        second_path = self.root / "another_name.pdf"
        second_path.write_bytes(self.original_bytes)

        second = import_local_pdf(
            self.repo, second_path
        )

        self.assertEqual(
            second["status"],
            "duplicate",
        )
        self.assertEqual(
            second["document_id"],
            first["document_id"],
        )
        self.assertEqual(
            len(self.repo.list_documents()),
            1,
        )

    def test_restores_soft_deleted_document(self):
        first = import_local_pdf(
            self.repo, self.source
        )

        self.assertTrue(
            self.repo.soft_delete(first["document_id"])
        )

        self.assertEqual(
            self.repo.list_documents(),
            [],
        )

        restored = import_local_pdf(
            self.repo, self.source
        )

        self.assertEqual(
            restored["status"],
            "restored",
        )
        self.assertEqual(
            restored["document_id"],
            first["document_id"],
        )

    def test_invalid_pdf_is_rejected(self):
        self.source.write_bytes(
            b"<html>Not a PDF</html>"
        )

        with self.assertRaises(TransferError):
            import_local_pdf(
                self.repo, self.source
            )

        self.assertEqual(
            self.repo.list_documents(),
            [],
        )
        self.assertFalse(
            (self.library / "documents").exists()
        )

    def test_non_pdf_extension_is_rejected(self):
        renamed = self.root / "research_notes.txt"
        renamed.write_bytes(self.original_bytes)

        with self.assertRaises(ValueError):
            import_local_pdf(
                self.repo, renamed
            )

        self.assertEqual(
            self.repo.list_documents(),
            [],
        )

    def test_size_limit_is_enforced(self):
        with patch(
            "PapersWithYou.documents.local_import.MAX_PDF_BYTES",
            10,
        ):
            with self.assertRaises(ValueError):
                import_local_pdf(
                    self.repo, self.source
                )

        self.assertEqual(
            self.repo.list_documents(),
            [],
        )

    def test_copy_hash_mismatch_cleans_staging(self):
        # Simulate a source whose contents changed
        # after the initial hash calculation.
        with patch(
            "PapersWithYou.documents.local_import.validate_pdf",
            return_value=(
                "0" * 64,
                len(self.original_bytes),
                1,
            ),
        ):
            with self.assertRaises(ValueError):
                import_local_pdf(
                    self.repo, self.source
                )

        self.assertEqual(
            self.repo.list_documents(),
            [],
        )

        documents_dir = self.library / "documents"

        self.assertEqual(
            list(documents_dir.iterdir()),
            [],
        )

        self.assertEqual(
            self.source.read_bytes(),
            self.original_bytes,
        )

    def test_database_failure_cleans_files(self):
        with patch.object(
            self.repo,
            "add",
            side_effect=sqlite3.OperationalError(
                "Simulated write failure"
            ),
        ):
            with self.assertRaises(
                sqlite3.OperationalError
            ):
                import_local_pdf(
                    self.repo, self.source
                )

        self.assertEqual(
            self.repo.list_documents(),
            [],
        )

        self.assertEqual(
            list(
                (self.library / "documents").iterdir()
            ),
            [],
        )

        self.assertEqual(
            self.source.read_bytes(),
            self.original_bytes,
        )

    def test_unfinished_folder_blocks_import(self):
        documents_dir = self.library / "documents"
        orphan = documents_dir / ".import-doc-test"

        orphan.mkdir(parents=True)

        with self.assertRaises(RuntimeError):
            import_local_pdf(
                self.repo, self.source
            )

        self.assertTrue(orphan.is_dir())
        self.assertEqual(
            self.repo.list_documents(),
            [],
        )

        # A failed import must not remove old evidence.
        self.assertEqual(
            list(documents_dir.iterdir()),
            [orphan],
        )

    def test_application_api(self):
        app = PapersWithYouApp(
            app_dir=self.root,
            library_root=self.library,
        )

        result = app.import_local_pdf(
            self.source
        )

        self.assertEqual(
            result["status"],
            "imported",
        )

        documents = app.list_documents()

        self.assertEqual(len(documents), 1)
        self.assertEqual(
            documents[0]["document_id"],
            result["document_id"],
        )

        self.assertEqual(
            Path(result["stored_path"]).read_bytes(),
            self.original_bytes,
        )


if __name__ == "__main__":
    unittest.main()
