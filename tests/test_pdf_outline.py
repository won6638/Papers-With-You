"""DI-2A PDF outline and document reference tests."""

import tempfile
import unittest

from pathlib import Path

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.outline import (
    PdfOutline,
    Section,
)


def write_pdf(path, count):
    writer = PdfWriter()

    for _ in range(count):
        writer.add_blank_page(
            width=300,
            height=200,
        )

    with path.open("wb") as stream:
        writer.write(stream)

    return path


class PdfOutlineTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        self.app = PapersWithYouApp(
            library_root=self.root / "library"
        )

        path = write_pdf(
            self.root / "sample.pdf",
            3,
        )

        doc_id = self.app.import_local_pdf(
            path
        )["document_id"]

        self.result = self.app.extract_document_text(
            doc_id
        )

        self.chapter = Section(
            "ch",
            "실험",
            1,
            2,
        )

        self.child = Section(
            "s1",
            "측정 결과",
            2,
            2,
            parent_id="ch",
        )

    def test_revision_keeps_separate_sources(self):
        first = PdfOutline.from_extraction(
            self.result
        )

        revised = self.app.import_revised_pdf(
            first.source.document_id,
            write_pdf(
                self.root / "revised.pdf",
                4,
            ),
            change_note="부록을 추가했습니다.",
        )

        second = PdfOutline.from_extraction(
            self.app.extract_document_text(
                revised["document_id"]
            )
        )

        a = first.source
        b = second.source

        self.assertEqual(
            a.family_id,
            b.family_id,
        )

        self.assertNotEqual(
            a.document_id,
            b.document_id,
        )

        self.assertNotEqual(
            a.sha256,
            b.sha256,
        )

        self.assertEqual(
            (a.version_number, b.version_number),
            (1, 2),
        )

    def test_pages_without_sections(self):
        outline = PdfOutline.from_extraction(
            self.result
        )

        self.assertEqual(
            [p.number for p in outline.pages],
            [1, 2, 3],
        )

        self.assertEqual(
            outline.children(),
            (),
        )

        self.assertIn(
            "NO_TEXT",
            outline.pages[0].issues,
        )

        self.assertEqual(
            outline.pages[0].verification_status,
            "needs_review",
        )

    def test_tree_and_page_lookup(self):
        outline = PdfOutline.from_extraction(
            self.result,
            [
                self.chapter,
                self.child,
            ],
        )

        self.assertEqual(
            outline.children(),
            (self.chapter,),
        )

        self.assertEqual(
            outline.children("ch"),
            (self.child,),
        )

        self.assertEqual(
            outline.sections_on_page(2),
            (self.chapter, self.child),
        )

        self.assertEqual(
            outline.sections_on_page(3),
            (),
        )

    def test_two_sections_can_share_a_page(self):
        other = Section(
            "s2",
            "고찰",
            2,
            2,
            parent_id="ch",
        )

        outline = PdfOutline.from_extraction(
            self.result,
            [
                self.chapter,
                self.child,
                other,
            ],
        )

        self.assertEqual(
            outline.children("ch"),
            (self.child, other),
        )

    def test_duplicate_id(self):
        with self.assertRaises(ValueError):
            PdfOutline.from_extraction(
                self.result,
                [
                    self.chapter,
                    self.chapter,
                ],
            )

    def test_missing_parent(self):
        with self.assertRaises(ValueError):
            PdfOutline.from_extraction(
                self.result,
                [self.child],
            )

    def test_child_outside_parent(self):
        child = Section(
            "x",
            "부록",
            2,
            3,
            parent_id="ch",
        )

        with self.assertRaises(ValueError):
            PdfOutline.from_extraction(
                self.result,
                [
                    self.chapter,
                    child,
                ],
            )

    def test_invalid_ranges(self):
        for start, end in [
            (0, 1),
            (2, 1),
            (1, 4),
            (True, 2),
        ]:
            with self.subTest(
                start=start,
                end=end,
            ):
                with self.assertRaises(ValueError):
                    PdfOutline.from_extraction(
                        self.result,
                        [
                            Section(
                                "x",
                                "실험",
                                start,
                                end,
                            )
                        ],
                    )

    def test_missing_page(self):
        self.result["pages"].pop(1)

        with self.assertRaises(ValueError):
            PdfOutline.from_extraction(
                self.result
            )

    def test_wrong_page_order(self):
        self.result["pages"].reverse()

        with self.assertRaises(ValueError):
            PdfOutline.from_extraction(
                self.result
            )


if __name__ == "__main__":
    unittest.main()
