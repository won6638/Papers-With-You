"""Document Intelligence-1A PDF extraction tests."""

import tempfile
import unittest

from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import (
    ContentStream,
    DictionaryObject,
    NameObject,
)

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.pdf_text import (
    inspect_page_text,
)


def write_pdf(path, *labels):
    writer = PdfWriter()

    for label in labels:
        page = writer.add_blank_page(
            width=300,
            height=200,
        )

        if not label:
            continue

        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })

        page["/Resources"][NameObject("/Font")] = (
            DictionaryObject({
                NameObject("/F1"): font,
            })
        )

        stream = ContentStream(None, writer)

        stream.set_data(
            (
                f"BT /F1 12 Tf 20 100 Td "
                f"({label}) Tj ET"
            ).encode("ascii")
        )

        page.replace_contents(stream)

    with path.open("wb") as output:
        writer.write(output)


class PdfTextTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name).resolve()

        self.app = PapersWithYouApp(
            library_root=self.root / "library"
        )

        source = self.root / "original.pdf"

        write_pdf(
            source,
            "Alpha",
            "",
            "Gamma",
        )

        result = self.app.import_local_pdf(
            source
        )

        self.doc_id = result["document_id"]

        self.stored = Path(
            result["stored_path"]
        )

    def test_keeps_page_numbers_and_original(self):
        before = self.stored.read_bytes()

        doc = self.app.get_document(
            self.doc_id
        )

        result = self.app.extract_document_text(
            self.doc_id
        )

        pages = result["pages"]

        self.assertEqual(
            result["page_count"],
            3,
        )

        self.assertEqual(
            [p["page_number"] for p in pages],
            [1, 2, 3],
        )

        self.assertEqual(
            [p["has_text"] for p in pages],
            [True, False, True],
        )

        self.assertIn(
            "Alpha",
            pages[0]["text"],
        )

        self.assertIn(
            "Gamma",
            pages[2]["text"],
        )

        self.assertEqual(
            result["sha256"],
            doc["file"]["sha256"],
        )

        self.assertEqual(
            self.stored.read_bytes(),
            before,
        )

        self.assertEqual(
            self.app.get_document(self.doc_id),
            doc,
        )

    def test_revision_keeps_distinct_sources(self):
        source = self.root / "revised.pdf"

        write_pdf(source, "Beta")

        new = self.app.import_revised_pdf(
            self.doc_id,
            source,
            change_note="본문을 수정했습니다.",
        )

        v1 = self.app.extract_document_text(
            self.doc_id
        )

        v2 = self.app.extract_document_text(
            new["document_id"]
        )

        self.assertEqual(
            v1["family_id"],
            v2["family_id"],
        )

        self.assertNotEqual(
            v1["document_id"],
            v2["document_id"],
        )

        self.assertEqual(
            (
                v1["version_number"],
                v2["version_number"],
            ),
            (1, 2),
        )

        self.assertIn(
            "Alpha",
            v1["pages"][0]["text"],
        )

        self.assertIn(
            "Beta",
            v2["pages"][0]["text"],
        )

    def test_deleted_document(self):
        self.app.delete_document(
            self.doc_id
        )

        with self.assertRaises(KeyError):
            self.app.extract_document_text(
                self.doc_id
            )

    def test_missing_file(self):
        self.stored.unlink()

        with self.assertRaises(FileNotFoundError):
            self.app.extract_document_text(
                self.doc_id
            )

    def test_same_size_change(self):
        data = self.stored.read_bytes()

        self.stored.write_bytes(
            b"!" + data[1:]
        )

        with self.assertRaisesRegex(
            ValueError,
            "일치하지 않습니다",
        ):
            self.app.extract_document_text(
                self.doc_id
            )

    def test_text_is_not_automatically_verified(self):
        pages = self.app.extract_document_text(
            self.doc_id
        )["pages"]

        self.assertEqual(
            pages[0]["verification_status"],
            "pending",
        )

        self.assertEqual(
            pages[0]["issues"],
            [],
        )

        self.assertEqual(
            pages[1]["verification_status"],
            "needs_review",
        )

        self.assertEqual(
            pages[1]["issues"],
            ["NO_TEXT"],
        )

    def test_page_number_only_needs_review(self):
        source = self.root / "page-number.pdf"

        write_pdf(source, "- 1 -")

        doc_id = self.app.import_local_pdf(
            source
        )["document_id"]

        page = self.app.extract_document_text(
            doc_id
        )["pages"][0]

        self.assertTrue(
            page["has_text"]
        )

        self.assertEqual(
            page["verification_status"],
            "needs_review",
        )

        self.assertIn(
            "POSSIBLE_PAGE_NUMBER_ONLY",
            page["issues"],
        )

    def test_suspicious_characters(self):
        self.assertEqual(
            inspect_page_text("정상 문장입니다."),
            [],
        )

        self.assertIn(
            "REPLACEMENT_CHARACTER",
            inspect_page_text("A\ufffd"),
        )

        self.assertIn(
            "PRIVATE_USE_CHARACTER",
            inspect_page_text("x\ue083y"),
        )


if __name__ == "__main__":
    unittest.main()
