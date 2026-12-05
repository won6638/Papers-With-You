
"""GUI-3 metadata browser tests (no downloads)."""

import unittest

from PySide6.QtWidgets import QApplication

from desktop.document_browser import (
    DocumentBrowser,
    filter_documents,
    format_details,
)


def make_document(doc_id, title, author, kind, tag):
    return {
        "document_id": doc_id,
        "document_type": kind,
        "metadata": {
            "title": title,
            "creators": [author],
            "description": "Test description",
            "tags": [tag],
            "identifiers": {
                "doi": f"10.1234/{doc_id}",
            },
        },
        "file": {
            "original_name": f"{doc_id}.pdf",
            "stored_path": (
                f"documents/{doc_id}/original.pdf"
            ),
            "size_bytes": 2048,
            "sha256": "a" * 64,
            "format": "pdf",
        },
        "source": {
            "kind": "arxiv",
            "reference": (
                "https://arxiv.org/abs/2601.00001v1"
            ),
            "imported_at": (
                "2026-12-05T00:00:00+00:00"
            ),
        },
        "processing": {
            "metadata": "completed",
            "text": "pending",
            "index": "not_indexed",
        },
    }


class FakeBackend:
    def __init__(self, documents):
        self.documents = {
            doc["document_id"]: doc
            for doc in documents
        }
        self.calls = []

    def get_document(self, doc_id):
        self.calls.append(doc_id)
        return self.documents.get(doc_id)


class BrowserTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.qt_app = (
            QApplication.instance()
            or QApplication([])
        )

    def setUp(self):
        self.documents = [
            make_document(
                "doc-one",
                "Attention Is All You Need",
                "Ashish Vaswani",
                "research_paper",
                "transformer",
            ),
            make_document(
                "doc-two",
                "Adam Optimizer",
                "Diederik Kingma",
                "technical_document",
                "optimization",
            ),
        ]

    def test_search_matches_title_author_tags_and_identifier(self):
        queries = (
            "attention",
            "VASWANI",
            "transformer",
            "10.1234/doc-one",
            "attention vaswani",
        )

        for query in queries:
            with self.subTest(query=query):
                matched = filter_documents(
                    self.documents, query
                )
                self.assertEqual(
                    [
                        item["document_id"]
                        for item in matched
                    ],
                    ["doc-one"],
                )

    def test_type_filter_and_combined_search(self):
        matched = filter_documents(
            self.documents,
            "optimizer",
            "technical_document",
        )

        self.assertEqual(len(matched), 1)
        self.assertEqual(
            matched[0]["document_id"],
            "doc-two",
        )

        self.assertEqual(
            filter_documents(
                self.documents,
                "optimizer",
                "research_paper",
            ),
            [],
        )

    def test_details_format_is_plain_text(self):
        text = format_details(self.documents[0])

        self.assertIn("Ashish Vaswani", text)
        self.assertIn(
            "SHA-256: " + "a" * 64,
            text,
        )
        self.assertIn(
            "Test description",
            text,
        )

    def test_widget_search_and_selection(self):
        backend = FakeBackend(self.documents)
        browser = DocumentBrowser(backend)

        try:
            browser.set_documents(self.documents)

            self.assertEqual(
                browser.tree.topLevelItemCount(),
                2,
            )
            self.assertTrue(
                browser.detail_text.isReadOnly()
            )

            browser.search_input.setText("adam")

            self.assertEqual(
                browser.tree.topLevelItemCount(),
                1,
            )
            self.assertIn(
                "Adam Optimizer",
                browser.detail_title.text(),
            )
            self.assertEqual(
                backend.calls[-1],
                "doc-two",
            )

            browser.type_filter.setCurrentIndex(
                browser.type_filter.findData(
                    "research_paper"
                )
            )

            self.assertEqual(
                browser.tree.topLevelItemCount(),
                0,
            )
            self.assertEqual(
                browser.detail_title.text(),
                "검색 결과 없음",
            )

        finally:
            browser.close()
            browser.deleteLater()
            self.qt_app.processEvents()


if __name__ == "__main__":
    unittest.main()
