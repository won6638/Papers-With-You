import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.outline import (
    PdfOutline,
    Section,
)
from PapersWithYou.documents.pdf_headings import (
    preview_outline,
    propose_headings,
    styled_text,
)


def guess(*texts, marked=()):
    pages = [
        {
            "page_number": i,
            "text": text,
        }
        for i, text in enumerate(texts, 1)
    ]

    return propose_headings(
        pages,
        [set(marked)] * len(pages),
    )


class HeadingTests(unittest.TestCase):

    def test_hierarchy(self):
        rows = guess(
            "1 Methods\n1.1 Encoder",
            "1.1.1 Attention\n2 Results",
            "References",
            marked=[
                "1.1 Encoder",
                "1.1.1 Attention",
            ],
        )

        self.assertEqual(
            [r["parent_id"] for r in rows],
            [
                None,
                "guess-1",
                "guess-2",
                None,
                None,
            ],
        )

        self.assertEqual(
            [r["end_page"] for r in rows],
            [2, 2, 2, 3, 3],
        )

    def test_korean_and_roman(self):
        rows = guess(
            "초록\nI. 서론\nII. 연구 방법\n참고문헌"
        )

        self.assertEqual(len(rows), 4)

    def test_body_and_lists(self):
        self.assertEqual(
            guess(
                "1 Install Python\n"
                "2 Load data\n"
                "2026 Report\n"
                "Figure 1. Results\n"
                "Results are preliminary."
            ),
            [],
        )

    def test_toc(self):
        rows = guess(
            "목차\n1 서론\n2 결론",
            "1 서론 .... 2\n2 결론 .... 4",
        )

        self.assertEqual(rows, [])

    def test_repeated_edges(self):
        rows = guess(
            *[
                f"Introduction\nBody {n}\nResults"
                for n in range(3)
            ]
        )

        self.assertEqual(rows, [])

    def test_no_false_parent(self):
        rows = guess(
            "1 Methods\n2 Results\n1.1 Analysis"
        )

        self.assertEqual(len(rows), 2)

    def test_blank_page(self):
        self.assertEqual(
            guess("", "- 2 -"),
            [],
        )

    def test_split_capitals(self):
        rows = guess(
            "1 I NTRODUCTION\n"
            "2 R ELATED WORK\n"
            "3 A MODEL\n"
            "Acknowledgements"
        )

        self.assertEqual(
            [r["title"] for r in rows],
            [
                "1 INTRODUCTION",
                "2 RELATED WORK",
                "Acknowledgements",
            ],
        )

    def test_unit_is_not_a_heading(self):
        rows = guess(
            "1 Methods\n10 ms\n1.1 Analysis",
            marked=["10 ms"],
        )

        self.assertEqual(
            [r["title"] for r in rows],
            [
                "1 Methods",
                "1.1 Analysis",
            ],
        )

        self.assertEqual(
            rows[1]["parent_id"],
            rows[0]["node_id"],
        )

    def test_abstract_prefix(self):
        rows = guess(
            "Abstract: " + "text " * 30,
            "Abstract: example",
        )

        self.assertEqual(
            [r["title"] for r in rows],
            ["Abstract"],
        )

    def test_inline_requires_separate_style(self):
        text = (
            "1 Methods\n"
            "1.1 Analysis\n"
            "1.1.1 Encoder. "
            + "body " * 30
        )

        self.assertEqual(
            len(guess(text)),
            2,
        )

        rows = guess(
            text,
            marked=["1.1.1 Encoder."],
        )

        self.assertEqual(
            rows[-1]["title"],
            "1.1.1 Encoder",
        )

        self.assertEqual(
            rows[-1]["parent_id"],
            rows[1]["node_id"],
        )

    def test_distinct_subsection_font(self):
        class Page:

            def extract_text(self, visitor_text):
                matrix = [
                    1, 0, 0,
                    1, 0, 0,
                ]

                parts = [
                    ("Body text " * 20, "/Regular", 10),
                    ("1.1 Encoder", "/Medium", 10),
                    ("1.2 Decoder", "/Regular", 10),
                    ("1.3 Small", "/Medium", 8),
                    ("2 Install Python", "/Medium", 10),
                ]

                for text, font, pt in parts:
                    visitor_text(
                        text,
                        matrix,
                        matrix,
                        {"/BaseFont": font},
                        pt,
                    )

                return "\n".join(
                    part[0] for part in parts
                )

        text, marked = styled_text(Page())

        self.assertEqual(
            marked,
            {"1.1 Encoder"},
        )

        self.assertIn(
            "1.3 Small",
            text,
        )


class HeadingApiTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        root = Path(temp.name).resolve()

        self.app = PapersWithYouApp(
            library_root=root / "library"
        )

        self.path = root / "sample.pdf"

    def register(self, bookmark=False):
        writer = PdfWriter()

        writer.add_blank_page(
            width=300,
            height=200,
        )

        if bookmark:
            writer.add_outline_item(
                "원본 목차",
                0,
            )

        with self.path.open("wb") as stream:
            writer.write(stream)

        return self.app.import_local_pdf(
            self.path
        )["document_id"]

    def test_merged_heading_preview(self):
        doc_id = self.register(True)

        candidates = guess(
            "1 원본 목차\n"
            "1.1 Analysis",
            marked=["1 원본 목차"],
        )

        with patch(
            "PapersWithYou.documents.pdf_text.propose_headings",
            return_value=candidates,
        ):
            result = self.app.extract_document_text(
                doc_id,
                infer_headings=True,
            )

        self.assertIn(
            "heading_merge",
            result,
        )

        outline = preview_outline(result)

        self.assertEqual(
            len(outline.sections),
            2,
        )

        self.assertEqual(
            outline.sections[0].title,
            "원본 목차",
        )

        self.assertEqual(
            outline.sections[1].parent_id,
            outline.sections[0].node_id,
        )

        self.assertEqual(
            len(result["bookmarks"]["sections"]),
            1,
        )

    def test_manual_overrides_merged_heading(self):
        doc_id = self.register(True)

        result = self.app.extract_document_text(
            doc_id,
            infer_headings=True,
        )

        manual = (
            Section(
                "manual-1",
                "사용자 지정 목차",
                1,
                1,
            ),
        )

        self.assertEqual(
            preview_outline(result, manual).sections,
            manual,
        )

        self.assertEqual(
            preview_outline(result, ()).sections,
            (),
        )

    def test_bookmark_priority(self):
        result = self.app.extract_document_text(
            self.register(True),
            infer_headings=True,
        )

        self.assertNotIn(
            "heading_candidates",
            result,
        )

        self.assertEqual(
            preview_outline(result).sections[0].title,
            "원본 목차",
        )

    def test_broken_bookmarks(self):
        bad = {
            "sections": [],
            "issues": ["BOOKMARK_READ_ERROR"],
        }

        with patch(
            "PapersWithYou.documents.pdf_text.read_bookmarks",
            return_value=bad,
        ):
            result = self.app.extract_document_text(
                self.register(),
                infer_headings=True,
            )

        self.assertNotIn(
            "heading_candidates",
            result,
        )

        self.assertEqual(
            result["bookmarks"],
            bad,
        )

    def test_manual_priority(self):
        result = self.app.extract_document_text(
            self.register(),
            infer_headings=True,
        )

        result["heading_candidates"] = guess(
            "1 Introduction"
        )

        manual = (
            Section("m1", "내 목차", 1, 1),
        )

        self.assertEqual(
            preview_outline(result, manual).sections,
            manual,
        )

        self.assertEqual(
            preview_outline(result, ()).sections,
            (),
        )

    def test_pdf_with_styles(self):
        try:
            from reportlab.pdfgen.canvas import Canvas

        except ImportError:
            self.skipTest(
                "PDF 평가용 ReportLab을 설치해 주십시오."
            )

        pdf = Canvas(
            str(self.path),
            pagesize=(400, 500),
        )

        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(20, 450, "1 Custom Model")

        pdf.setFont("Helvetica", 15)
        pdf.drawString(20, 420, "1.1 Encoder")

        pdf.setFont("Helvetica", 10)

        pdf.drawString(
            20,
            380,
            "This is the main body of our paper about a new model.",
        )

        pdf.drawString(
            20,
            350,
            "2 Install Python",
        )

        pdf.save()

        doc_id = self.app.import_local_pdf(
            self.path
        )["document_id"]

        plain = self.app.extract_document_text(
            doc_id
        )

        result = self.app.extract_document_text(
            doc_id,
            infer_headings=True,
        )

        self.assertNotIn(
            "heading_candidates",
            plain,
        )

        self.assertEqual(
            plain["pages"],
            result["pages"],
        )

        self.assertEqual(
            PdfOutline.from_extraction(result).sections,
            (),
        )

        self.assertEqual(
            preview_outline(result).sections,
            (
                Section(
                    "guess-1",
                    "1 Custom Model",
                    1,
                    1,
                ),
                Section(
                    "guess-2",
                    "1.1 Encoder",
                    1,
                    1,
                    "guess-1",
                ),
            ),
        )


if __name__ == "__main__":
    unittest.main()
