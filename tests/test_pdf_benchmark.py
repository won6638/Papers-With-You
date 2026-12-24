import json
import tempfile
import unittest

from importlib.util import find_spec
from pathlib import Path

from pypdf import PdfReader

from PapersWithYou.application import PapersWithYouApp


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    find_spec("reportlab") and find_spec("PIL"),
    "PDF 평가용 패키지를 설치해 주십시오.",
)
class PdfBenchmarkTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from pdf_bench.generate import build_pdf

        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)

        root = Path(temp.name).resolve()

        cls.path = root / "sample.pdf"

        build_pdf(cls.path)

        key = ROOT / "pdf_bench" / "expected.json"

        cls.gold = json.loads(
            key.read_text(encoding="utf-8")
        )

        app = PapersWithYouApp(
            library_root=root / "library"
        )

        doc = app.import_local_pdf(cls.path)

        cls.result = app.extract_document_text(
            doc["document_id"]
        )

        cls.pages = cls.result["pages"]

    def test_page_mapping(self):
        expected = self.gold["pages"]

        numbers = list(range(1, 11))

        self.assertEqual(
            self.gold["version"],
            1,
        )

        self.assertEqual(
            [p["page"] for p in expected],
            numbers,
        )

        self.assertEqual(
            len({p["case"] for p in expected}),
            10,
        )

        self.assertTrue(
            all(p["facts"] for p in expected)
        )

        self.assertEqual(
            self.result["page_count"],
            10,
        )

        self.assertEqual(
            [p["page_number"] for p in self.pages],
            numbers,
        )

    def test_digital_text(self):
        for item in self.gold["pages"]:
            with self.subTest(case=item["case"]):
                page = self.pages[item["page"] - 1]

                text = " ".join(
                    page["text"].split()
                )

                for anchor in item["anchors"]:
                    self.assertIn(
                        f" {anchor} ",
                        f" {text} ",
                    )

    def test_scan_and_blank(self):
        with self.path.open("rb") as stream:
            pdf = PdfReader(
                stream,
                strict=True,
            )

            self.assertEqual(
                len(pdf.pages[6].images),
                1,
            )

            self.assertEqual(
                len(pdf.pages[9].images),
                0,
            )

        for index in (6, 9):
            page = self.pages[index]

            self.assertFalse(
                page["text"].strip()
            )

            self.assertIn(
                "NO_TEXT",
                page["issues"],
            )

            self.assertEqual(
                page["verification_status"],
                "needs_review",
            )

    def test_footer_is_not_body(self):
        page = self.pages[7]

        self.assertEqual(
            page["text"].strip(),
            "- 8 -",
        )

        self.assertIn(
            "POSSIBLE_PAGE_NUMBER_ONLY",
            page["issues"],
        )

        self.assertEqual(
            page["verification_status"],
            "needs_review",
        )

    def test_no_automatic_verification(self):
        for page in self.pages:
            self.assertIn(
                page["verification_status"],
                {"pending", "needs_review"},
            )
