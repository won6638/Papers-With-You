import unittest

from PapersWithYou.documents.pdf_headings import (
    analyze_heading_page,
    propose_headings,
)


class SamplePage:

    def __init__(self, parts):
        self.parts = parts

        self.text = "".join(
            p[0] for p in parts
        )

    def extract_text(self, visitor_text):
        for text, x, y, font, size in self.parts:
            visitor_text(
                text,
                [1, 0, 0, 1, 0, 0],
                [1, 0, 0, 1, x, y],
                {"/BaseFont": font},
                size,
            )

        return self.text


def read(*parts):
    page = SamplePage(parts)

    raw, marked, view = (
        analyze_heading_page(page)
    )

    rows = propose_headings(
        [
            {
                "page_number": 1,
                "text": view,
            }
        ],
        [marked],
    )

    return raw, rows


class HeadingWrapTests(unittest.TestCase):

    first = (
        "1 Design of\n",
        50,
        700,
        "/Bold",
        12,
    )

    second = (
        "New Systems\n",
        74,
        686,
        "/Bold",
        12,
    )

    def test_wrap_preserves_source_and_parent(self):
        raw, rows = read(
            self.first,
            self.second,
            ("1.1 Analysis", 50, 650, "/Bold", 12),
        )

        self.assertEqual(
            raw,
            "1 Design of\nNew Systems\n1.1 Analysis",
        )

        self.assertEqual(
            rows[0]["title"],
            "1 Design of New Systems",
        )

        self.assertEqual(
            rows[1]["parent_id"],
            rows[0]["node_id"],
        )

    def test_other_column(self):
        _, rows = read(
            self.first,
            ("Other", 320, 686, "/Bold", 12),
        )

        self.assertEqual(
            rows[0]["title"],
            "1 Design of",
        )

    def test_other_font(self):
        _, rows = read(
            self.first,
            ("Body", 74, 686, "/Regular", 12),
        )

        self.assertEqual(
            rows[0]["title"],
            "1 Design of",
        )

    def test_large_gap(self):
        _, rows = read(
            self.first,
            ("Other", 74, 620, "/Bold", 12),
        )

        self.assertEqual(
            rows[0]["title"],
            "1 Design of",
        )

    def test_next_heading(self):
        _, rows = read(
            self.first,
            ("References", 74, 686, "/Bold", 12),
        )

        self.assertEqual(
            [r["title"] for r in rows],
            [
                "1 Design of",
                "References",
            ],
        )

    def test_ambiguous_pair(self):
        _, rows = read(
            self.first,
            self.second,
            self.first,
            self.second,
        )

        self.assertEqual(
            [r["title"] for r in rows],
            ["1 Design of"] * 2,
        )

    def test_small_caps(self):
        _, rows = read(
            ("1 F", 50, 700, "/Bold", 12),
            (" AST", 62, 700, "/Bold", 9),
            (" SEARCH\n", 86, 700, "/Bold", 12),
            ("Algorithms", 74, 686, "/Bold", 12),
            ("\nBody text " * 12, 50, 640, "/Regular", 10),
        )

        self.assertEqual(
            rows[0]["title"],
            "1 FAST SEARCH Algorithms",
        )

    def test_page_vocabulary(self):
        raw, rows = read(
            ("1 A BC and A MODEL\n", 50, 700, "/Bold", 12),
            ("We use ABC in this work.", 50, 650, "/Regular", 10),
        )

        self.assertIn(
            "A BC",
            raw,
        )

        self.assertEqual(
            rows[0]["title"],
            "1 ABC and A MODEL",
        )


if __name__ == "__main__":
    unittest.main()
