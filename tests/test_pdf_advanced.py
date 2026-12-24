import ast
import json
import tempfile
import unittest

from importlib.util import find_spec
from pathlib import Path

from PapersWithYou.application import PapersWithYouApp


def python_tree(text):
    return ast.dump(
        ast.parse(text)
    )


@unittest.skipUnless(
    find_spec("reportlab") and find_spec("PIL"),
    "PDF 평가용 패키지를 설치해 주십시오.",
)
class AdvancedPdfTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from pdf_bench.advanced import (
            build_pdf,
            read_modes,
        )

        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)

        root = Path(temp.name).resolve()

        path = root / "advanced.pdf"

        build_pdf(path)

        key = (
            Path(__file__).resolve().parents[1]
            / "pdf_bench"
        )

        data = (
            key / "advanced_expected.json"
        ).read_text(encoding="utf-8")

        cls.gold = json.loads(data)["pages"]

        app = PapersWithYouApp(
            library_root=root / "library"
        )

        doc = app.import_local_pdf(path)

        result = app.extract_document_text(
            doc["document_id"]
        )

        cls.pages = result["pages"]
        cls.modes = read_modes(path)

    def test_mapping(self):
        numbers = list(range(1, 15))

        self.assertEqual(
            [p["page"] for p in self.gold],
            numbers,
        )

        self.assertEqual(
            [p["page_number"] for p in self.pages],
            numbers,
        )

        self.assertEqual(
            len(self.modes),
            14,
        )

    def test_math_characters(self):
        for i in range(7):
            with self.subTest(page=i + 1):
                text = "".join(
                    self.pages[i]["text"].split()
                )

                self.assertCountEqual(
                    text,
                    self.gold[i]["glyphs"],
                )

    def test_layout_digit_order(self):
        def digits(text):
            return "".join(
                c for c in text
                if c.isdigit()
            )

        for n in (2, 3, 5, 6):
            with self.subTest(page=n):
                layout = self.modes[n - 1][1]

                self.assertEqual(
                    digits(layout),
                    digits(
                        self.gold[n - 1]["glyphs"]
                    ),
                )

    def test_python_blocks(self):
        for n in (8, 9, 10, 11):
            with self.subTest(page=n):
                layout = self.modes[n - 1][1]

                expected = self.gold[n - 1]["code"]

                self.assertEqual(
                    python_tree(layout),
                    python_tree(expected),
                )

        self.assertNotEqual(
            python_tree(self.gold[9]["code"]),
            python_tree(self.gold[10]["code"]),
        )

    def test_image_requires_review(self):
        page = self.pages[11]

        self.assertIn(
            "NO_TEXT",
            page["issues"],
        )

        self.assertEqual(
            page["verification_status"],
            "needs_review",
        )

    def test_c_operators(self):
        for n in (13, 14):
            with self.subTest(page=n):
                text = self.pages[n - 1]["text"]

                self.assertEqual(
                    text.rstrip("\r\n"),
                    self.gold[n - 1]["code"],
                )
