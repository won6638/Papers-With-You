
"""Offline tests for the Paper-to-Document adapter."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pypdf import PdfWriter

from PapersWithYou.model import Paper
from PapersWithYou.net import TransferError
from PapersWithYou.documents.adapters import (
    prepare_arxiv_document,
)


class DocumentAdapterTests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.pdf = self.root / "example.pdf"

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(self.pdf)

        self.paper = Paper(
            provider="arxiv",
            paper_id="2601.00001",
            version="v1",
            title="Example Research Paper",
            authors=["Alice", "Bob"],
            abstract="Example abstract.",
            categories=["cs.AI", "cs.LG"],
            published="2026-01-01",
            updated="2026-01-02",
            landing_url="https://arxiv.org/abs/2601.00001v1",
            pdf_url="https://arxiv.org/pdf/2601.00001v1",
            doi="10.1234/example",
        )

    def test_paper_fields_mapped(self):
        doc = prepare_arxiv_document(self.paper, self.pdf)

        self.assertEqual(
            doc.document_type,
            "research_paper",
        )
        self.assertEqual(
            doc.metadata.title,
            "Example Research Paper",
        )
        self.assertEqual(
            doc.metadata.creators,
            ["Alice", "Bob"],
        )
        self.assertEqual(
            doc.metadata.description,
            "Example abstract.",
        )
        self.assertEqual(
            doc.metadata.tags,
            ["cs.AI", "cs.LG"],
        )
        self.assertEqual(
            doc.metadata.issued_at,
            "2026-01-01",
        )

    def test_identifiers_and_provenance(self):
        doc = prepare_arxiv_document(self.paper, self.pdf)

        self.assertEqual(
            doc.metadata.identifiers["arxiv"],
            "2601.00001v1",
        )
        self.assertEqual(
            doc.metadata.identifiers["doi"],
            "10.1234/example",
        )
        self.assertEqual(
            doc.source.reference,
            self.paper.key,
        )
        self.assertEqual(
            doc.provenance["creators"]["method"],
            "provider",
        )

    def test_missing_doi(self):
        paper = replace(self.paper, doi="")
        doc = prepare_arxiv_document(paper, self.pdf)

        self.assertNotIn(
            "doi",
            doc.metadata.identifiers,
        )

    def test_no_copy_or_database_creation(self):
        doc = prepare_arxiv_document(self.paper, self.pdf)

        self.assertTrue(self.pdf.is_file())
        self.assertFalse(
            (self.root / doc.file.stored_path).exists()
        )
        self.assertFalse(
            (self.root / "library.sqlite3").exists()
        )

    def test_reject_wrong_provider(self):
        paper = replace(self.paper, provider="other")

        with self.assertRaises(TransferError):
            prepare_arxiv_document(paper, self.pdf)

    def test_reject_invalid_pdf(self):
        self.pdf.write_bytes(b"not a PDF")

        with self.assertRaises(TransferError):
            prepare_arxiv_document(self.paper, self.pdf)


if __name__ == "__main__":
    unittest.main()
