
"""Offline tests for safe arXiv PDF imports."""

import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from PapersWithYou.model import Paper
from PapersWithYou.net import TransferError
from PapersWithYou.documents.repository import DocumentRepository
from PapersWithYou.documents.importer import import_arxiv_pdf


class DocumentImporterTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.repo = DocumentRepository(
            self.root / 'library'
        )
        self.addCleanup(self.repo.close)

        self.source = self.root / 'research.pdf'

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(self.source)

        self.paper = Paper(
            provider='arxiv',
            paper_id='2601.00001',
            version='v1',
            title='Example Research Paper',
            authors=['Alice'],
            abstract='Example abstract',
            categories=['cs.AI'],
            published='2026-01-01',
            updated='2026-01-02',
            landing_url='https://arxiv.org/abs/2601.00001v1',
            pdf_url='https://arxiv.org/pdf/2601.00001v1',
            doi='10.1234/example',
        )

    def test_import_and_snapshot(self):
        result = import_arxiv_pdf(
            self.repo,
            self.paper,
            self.source,
        )

        self.assertEqual(result['status'], 'imported')

        document = self.repo.get(
            result['document_id']
        )

        stored = (
            self.repo.root / document.file.stored_path
        )

        self.assertEqual(
            stored.read_bytes(),
            self.source.read_bytes(),
        )

        metadata = json.loads(
            (stored.parent / 'source_metadata.json').read_text(
                encoding='utf-8'
            )
        )

        self.assertEqual(
            metadata['paper']['updated'],
            '2026-01-02',
        )

        self.assertEqual(
            document.processing['metadata'],
            'completed',
        )

    def test_duplicate_reuses_document(self):
        first = import_arxiv_pdf(
            self.repo, self.paper, self.source
        )

        second = import_arxiv_pdf(
            self.repo, self.paper, self.source
        )

        self.assertEqual(
            second['status'], 'duplicate'
        )

        self.assertEqual(
            first['document_id'],
            second['document_id'],
        )

        self.assertEqual(
            len(self.repo.list_documents()),
            1,
        )

    def test_restores_deleted_document(self):
        first = import_arxiv_pdf(
            self.repo, self.paper, self.source
        )

        self.repo.soft_delete(
            first['document_id']
        )

        result = import_arxiv_pdf(
            self.repo, self.paper, self.source
        )

        self.assertEqual(
            result['status'], 'restored'
        )

        self.assertIsNotNone(
            self.repo.get(first['document_id'])
        )

    def test_database_failure_cleans_files(self):
        with patch.object(
            self.repo,
            'add',
            side_effect=RuntimeError('simulated DB error'),
        ):
            with self.assertRaises(RuntimeError):
                import_arxiv_pdf(
                    self.repo, self.paper, self.source
                )

        self.assertEqual(
            list((self.repo.root / 'documents').iterdir()),
            [],
        )

        self.assertTrue(self.source.is_file())

    def test_invalid_pdf_is_rejected(self):
        self.source.write_bytes(b'not a PDF')

        with self.assertRaises(TransferError):
            import_arxiv_pdf(
                self.repo, self.paper, self.source
            )

        self.assertFalse(
            (self.repo.root / 'documents').exists()
        )

    def test_missing_registered_file_is_rejected(self):
        first = import_arxiv_pdf(
            self.repo, self.paper, self.source
        )

        Path(first['stored_path']).unlink()

        with self.assertRaises(RuntimeError):
            import_arxiv_pdf(
                self.repo, self.paper, self.source
            )


if __name__ == '__main__':
    unittest.main()
