"""PDF 목차 통합 기능 테스트."""

import unittest

from copy import deepcopy

from PapersWithYou.documents.pdf_heading_merge import (
    merge_headings,
)


def node(
    node_id,
    title,
    start,
    parent=None,
    end=10,
):
    return {
        "node_id": node_id,
        "title": title,
        "start_page": start,
        "end_page": end,
        "parent_id": parent,
    }


class HeadingMergeTests(unittest.TestCase):

    def merge(self, bookmarks, candidates):
        return merge_headings(
            bookmarks,
            candidates,
            10,
        )

    def test_duplicate_heading(self):
        result = self.merge(
            [
                node("bm-1", "Methods", 2),
            ],
            [
                node("guess-1", "2 METHODS", 2),
            ],
        )

        self.assertEqual(
            len(result["sections"]),
            1,
        )

        self.assertEqual(
            result["sections"][0]["title"],
            "Methods",
        )

        self.assertEqual(
            result["sources"]["bm-1"]["source"],
            "both",
        )

        self.assertEqual(
            result["conflicts"],
            [],
        )

    def test_child_parent_remapping(self):
        result = self.merge(
            [
                node("bm-1", "Methods", 2),
                node("bm-2", "Results", 5),
            ],
            [
                node("guess-1", "2 Methods", 2),
                node(
                    "guess-2",
                    "2.1 Dataset",
                    3,
                    "guess-1",
                ),
                node("guess-3", "3 Results", 5),
            ],
        )

        rows = result["sections"]

        self.assertEqual(len(rows), 3)

        self.assertEqual(
            rows[1]["parent_id"],
            "bm-1",
        )

        self.assertEqual(
            rows[1]["end_page"],
            4,
        )

        self.assertEqual(
            result["sources"]["guess-2"]["source"],
            "rule",
        )

    def test_bookmark_preserved(self):
        result = self.merge(
            [
                node("bm-1", "Introduction", 1),
                node("bm-2", "Methods", 2),
                node("bm-3", "Results", 6),
            ],
            [],
        )

        self.assertEqual(
            [s["node_id"] for s in result["sections"]],
            ["bm-1", "bm-2", "bm-3"],
        )

        self.assertEqual(
            result["sources"]["bm-2"]["source"],
            "bookmark",
        )

    def test_source_is_unchanged(self):
        bookmarks = [
            node("bm-1", "Methods", 2),
        ]

        candidates = [
            node("guess-1", "2 Methods", 2),
            node(
                "guess-2",
                "2.1 Dataset",
                3,
                "guess-1",
            ),
        ]

        before_bookmarks = deepcopy(bookmarks)
        before_candidates = deepcopy(candidates)

        self.merge(bookmarks, candidates)

        self.assertEqual(
            bookmarks,
            before_bookmarks,
        )

        self.assertEqual(
            candidates,
            before_candidates,
        )

    def test_page_conflict(self):
        result = self.merge(
            [
                node("bm-1", "Methods", 2),
            ],
            [
                node("guess-1", "2 Methods", 3),
            ],
        )

        self.assertEqual(
            len(result["sections"]),
            1,
        )

        self.assertEqual(
            result["conflicts"][0]["reason"],
            "PAGE_CONFLICT",
        )

    def test_title_conflict(self):
        result = self.merge(
            [
                node("bm-1", "2 Methods", 2),
            ],
            [
                node("guess-1", "2 Experiments", 2),
            ],
        )

        self.assertEqual(
            result["conflicts"][0]["reason"],
            "TITLE_CONFLICT",
        )

    def test_number_conflict(self):
        result = self.merge(
            [
                node("bm-1", "2 Methods", 2),
            ],
            [
                node("guess-1", "3 Methods", 2),
            ],
        )

        self.assertEqual(
            result["conflicts"][0]["reason"],
            "NUMBER_CONFLICT",
        )

    def test_missing_parent(self):
        result = self.merge(
            [
                node("bm-1", "Introduction", 1),
            ],
            [
                node(
                    "guess-2",
                    "2.1 Dataset",
                    3,
                    "guess-1",
                ),
            ],
        )

        self.assertEqual(
            result["conflicts"][0]["reason"],
            "MISSING_PARENT",
        )

        self.assertEqual(
            len(result["sections"]),
            1,
        )

    def test_parent_conflict(self):
        result = self.merge(
            [
                node("bm-1", "Methods", 2),
                node(
                    "bm-2",
                    "Dataset",
                    3,
                    "bm-1",
                ),
            ],
            [
                node("guess-1", "2 Methods", 2),
                node("guess-2", "Dataset", 3),
            ],
        )

        self.assertEqual(
            result["conflicts"][0]["reason"],
            "PARENT_CONFLICT",
        )

        self.assertEqual(
            result["sections"][1]["parent_id"],
            "bm-1",
        )

    def test_ambiguous_match(self):
        result = self.merge(
            [
                node("bm-1", "Results", 3),
                node("bm-2", "Results", 3),
            ],
            [
                node("guess-1", "Results", 3),
            ],
        )

        self.assertEqual(
            result["conflicts"][0]["reason"],
            "AMBIGUOUS_MATCH",
        )

        self.assertEqual(
            len(result["sections"]),
            2,
        )

    def test_same_page_child(self):
        result = self.merge(
            [
                node("bm-1", "Methods", 2),
                node("bm-2", "Results", 4),
            ],
            [
                node("guess-1", "2 Methods", 2),
                node(
                    "guess-2",
                    "2.1 Dataset",
                    4,
                    "guess-1",
                ),
                node("guess-3", "3 Results", 4),
            ],
        )

        rows = result["sections"]

        self.assertEqual(
            rows[0]["end_page"],
            4,
        )

        self.assertEqual(
            rows[1]["end_page"],
            4,
        )

        self.assertEqual(
            rows[1]["parent_id"],
            "bm-1",
        )

    def test_structure_conflict(self):
        result = self.merge(
            [
                node("bm-1", "Methods", 2),
                node(
                    "bm-2",
                    "Dataset",
                    5,
                    "bm-1",
                ),
            ],
            [
                node("guess-1", "2 Methods", 2),
                node("guess-2", "3 Results", 3),
            ],
        )

        self.assertEqual(
            result["conflicts"][0]["reason"],
            "STRUCTURE_CONFLICT",
        )

        self.assertEqual(
            len(result["sections"]),
            2,
        )

    def test_duplicate_rule(self):
        result = self.merge(
            [],
            [
                node("guess-1", "Methods", 2),
                node("guess-2", "Methods", 2),
            ],
        )

        self.assertEqual(
            len(result["sections"]),
            1,
        )

        self.assertEqual(
            result["conflicts"][0]["reason"],
            "DUPLICATE_RULE",
        )


if __name__ == "__main__":
    unittest.main()
