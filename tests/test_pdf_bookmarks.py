import tempfile
import unittest

from pathlib import Path
from unittest.mock import PropertyMock, patch

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import (
    DictionaryObject,
    NameObject,
    TextStringObject,
)

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.outline import (
    PdfOutline,
    Section,
)


class PdfBookmarkTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        root = Path(temp.name).resolve()

        self.app = PapersWithYouApp(
            library_root=root / "library"
        )

        self.path = root / "sample.pdf"

        self.writer = PdfWriter()

        for _ in range(6):
            self.writer.add_blank_page(
                width=300,
                height=200,
            )

        self.add = self.writer.add_outline_item

    def register(self):
        with self.path.open("wb") as stream:
            self.writer.write(stream)

        return self.app.import_local_pdf(
            self.path
        )

    def read(self):
        doc_id = self.register()["document_id"]

        result = self.app.extract_document_text(
            doc_id,
            include_bookmarks=True,
        )

        self.issues = result["bookmarks"]["issues"]

        return PdfOutline.from_extraction(
            result
        )

    def test_nested(self):
        chapter = self.add("방법", 0)

        part = self.add(
            "학습",
            1,
            parent=chapter,
        )

        self.add(
            "설정",
            2,
            parent=part,
        )

        self.add("결과", 4)

        outline = self.read()

        self.assertEqual(self.issues, [])

        self.assertEqual(
            outline.sections,
            (
                Section("bm-1", "방법", 1, 4),
                Section("bm-2", "학습", 2, 4, "bm-1"),
                Section("bm-3", "설정", 3, 4, "bm-2"),
                Section("bm-4", "결과", 5, 6),
            ),
        )

    def test_no_bookmarks(self):
        outline = self.read()

        self.assertEqual(outline.sections, ())
        self.assertEqual(len(outline.pages), 6)
        self.assertEqual(self.issues, [])

    def test_shared_page(self):
        parent = self.add("실험", 0)

        self.add(
            "측정",
            2,
            parent=parent,
        )

        self.add("결론", 2)

        outline = self.read()

        self.assertEqual(
            len(outline.sections_on_page(3)),
            3,
        )

        self.assertEqual(
            outline.sections[0].end_page,
            3,
        )

        self.assertEqual(
            outline.sections[1].end_page,
            3,
        )

    def test_out_of_order(self):
        self.add("뒤", 4)
        self.add("앞", 1)

        self.assertEqual(
            self.read().sections,
            (),
        )

        self.assertIn(
            "OUT_OF_ORDER",
            self.issues,
        )

    def test_invalid_page(self):
        self.add("잘못된 위치", 99)
        self.add("정상", 1)

        self.assertEqual(
            self.read().sections[0].title,
            "정상",
        )

        self.assertIn(
            "UNRESOLVED_TARGET",
            self.issues,
        )

    def test_external_parent(self):
        self.add("이전 장", 0)

        link = self.add(
            "외부 링크",
            None,
        )

        link.get_object()[NameObject("/A")] = (
            DictionaryObject({
                NameObject("/S"): NameObject("/URI"),
                NameObject("/URI"): TextStringObject(
                    "https://example.invalid/"
                ),
            })
        )

        self.add(
            "내부 항목",
            2,
            parent=link,
        )

        outline = self.read()

        self.assertEqual(
            [s.title for s in outline.children()],
            ["이전 장", "내부 항목"],
        )

        self.assertIn(
            "UNRESOLVED_TARGET",
            self.issues,
        )

    def test_blank_title(self):
        self.add("   ", 1)

        self.assertEqual(
            self.read().sections,
            (),
        )

        self.assertIn(
            "EMPTY_TITLE",
            self.issues,
        )

    def test_read_error_keeps_pages(self):
        doc_id = self.register()["document_id"]

        with patch.object(
            PdfReader,
            "outline",
            new_callable=PropertyMock,
        ) as prop:

            prop.side_effect = PdfReadError(
                "책갈피를 읽을 수 없습니다."
            )

            result = self.app.extract_document_text(
                doc_id,
                include_bookmarks=True,
            )

        self.assertEqual(
            len(result["pages"]),
            6,
        )

        self.assertEqual(
            result["bookmarks"]["issues"],
            ["BOOKMARK_READ_ERROR"],
        )

    def test_opt_in_and_manual_priority(self):
        self.add("자동", 0)

        doc_id = self.register()["document_id"]

        self.assertNotIn(
            "bookmarks",
            self.app.extract_document_text(doc_id),
        )

        result = self.app.extract_document_text(
            doc_id,
            include_bookmarks=True,
        )

        manual = (
            Section("m1", "직접 작성", 1, 3),
        )

        self.assertEqual(
            PdfOutline.from_extraction(
                result,
                manual,
            ).sections,
            manual,
        )

        self.assertEqual(
            PdfOutline.from_extraction(
                result,
                (),
            ).sections,
            (),
        )

    def test_tampered_file(self):
        doc = self.register()

        path = Path(doc["stored_path"])

        data = path.read_bytes()

        path.write_bytes(
            b"!" + data[1:]
        )

        with self.assertRaises(ValueError):
            self.app.extract_document_text(
                doc["document_id"],
                include_bookmarks=True,
            )


if __name__ == "__main__":
    unittest.main()
