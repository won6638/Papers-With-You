import unittest
from dataclasses import replace

from PapersWithYou.documents.outline import (
    DocumentRef,
    PageInfo,
    PdfOutline,
    Section,
)

from PapersWithYou.documents.pdf_blocks import (
    BBox,
    PageRegion,
    PdfBlock,
    PdfLayout,
)


class PdfBlockTests(unittest.TestCase):

    def setUp(self):
        self.source = DocumentRef(
            "doc-1",
            "fam-1",
            1,
            "a" * 64,
        )

        pages = tuple(
            PageInfo(i, (), "pending")
            for i in range(1, 4)
        )

        self.outline = PdfOutline(
            self.source,
            pages,
            (Section("s1", "결과", 1, 2),),
        )

        self.box = BBox(0.1, 0.2, 0.7, 0.8)

        self.table = PdfBlock(
            self.source,
            "b1",
            "table",
            (
                PageRegion(1, self.box),
                PageRegion(2),
            ),
            section_id="s1",
        )

    def test_pixel_scaling(self):
        self.assertEqual(
            self.box.to_pixels(100, 50),
            (10, 10, 70, 40),
        )

        self.assertEqual(
            self.box.to_pixels(200, 100),
            (20, 20, 140, 80),
        )

    def test_benchmark_chart(self):
        # 평가용 PDF 6쪽의 그래프
        # PDF의 y축은 아래에서 시작합니다.
        top = 260 - (85 + 120)
        bottom = 260 - 85

        box = BBox(
            90 / 420,
            top / 260,
            330 / 420,
            bottom / 260,
        )

        self.assertEqual(
            box.to_pixels(840, 520),
            (180, 110, 660, 350),
        )

    def test_outward_rounding(self):
        self.assertEqual(
            self.box.to_pixels(11, 11),
            (1, 2, 8, 9),
        )

    def test_invalid_boxes(self):
        for coords in [
            (-0.1, 0, 1, 1),
            (0, 0, 1.1, 1),
            (0, 0, 0, 1),
            (0, 1, 1, 0),
            (False, 0, 1, 1),
            (0, 0, float("nan"), 1),
        ]:
            with self.subTest(coords=coords):
                with self.assertRaises(ValueError):
                    BBox(*coords)

    def test_invalid_dimensions(self):
        with self.assertRaises(ValueError):
            self.box.to_pixels(100, 0)

    def test_table_on_two_pages(self):
        layout = PdfLayout(
            self.outline,
            (self.table,),
        )

        self.assertEqual(
            layout.blocks_on_page(1),
            (self.table,),
        )

        self.assertEqual(
            layout.blocks_on_page(2),
            (self.table,),
        )

        self.assertEqual(
            layout.blocks_on_page(3),
            (),
        )

        self.assertIsNone(
            self.table.regions[1].bbox
        )

    def test_unknown_without_section(self):
        block = PdfBlock(
            self.source,
            "b2",
            "unknown",
            (PageRegion(3),),
        )

        layout = PdfLayout(
            self.outline,
            (block,),
        )

        self.assertEqual(
            layout.blocks_on_page(3),
            (block,),
        )

    def test_wrong_revision(self):
        v2 = DocumentRef(
            "doc-2",
            "fam-1",
            2,
            "b" * 64,
        )

        with self.assertRaises(ValueError):
            PdfLayout(
                self.outline,
                (replace(self.table, source=v2),),
            )

    def test_duplicate_id(self):
        with self.assertRaises(ValueError):
            PdfLayout(
                self.outline,
                (self.table, self.table),
            )

    def test_missing_section(self):
        with self.assertRaises(ValueError):
            PdfLayout(
                self.outline,
                (replace(self.table, section_id="x"),),
            )

    def test_outside_section(self):
        block = replace(
            self.table,
            regions=(PageRegion(3),),
        )

        with self.assertRaises(ValueError):
            PdfLayout(
                self.outline,
                (block,),
            )

    def test_outside_document(self):
        block = PdfBlock(
            self.source,
            "b3",
            "code",
            (PageRegion(4),),
        )

        with self.assertRaises(ValueError):
            PdfLayout(
                self.outline,
                (block,),
            )

    def test_missing_location(self):
        with self.assertRaises(ValueError):
            replace(self.table, regions=())


if __name__ == "__main__":
    unittest.main()
