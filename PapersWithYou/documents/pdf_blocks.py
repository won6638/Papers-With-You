"""PDF의 내용 영역과 원본 버전 및 목차를 연결한다."""

from dataclasses import dataclass
from math import ceil, floor

from .outline import DocumentRef, PdfOutline


BLOCK_KINDS = frozenset({
    "title", "heading", "paragraph", "list", "table",
    "formula", "code", "figure", "chart", "caption",
    "footnote", "reference", "header", "footer", "unknown",
}) # 초기 유형 15개

@dataclass(frozen=True, slots=True)
class BBox:
    """화면에 표시된 페이지의 왼쪽 위를 기준으로 한 비율."""

    left: float
    top: float
    right: float
    bottom: float

    def __post_init__(self):
        values = (self.left, self.top, self.right, self.bottom)

        if any(type(v) not in (int, float) for v in values):
            raise ValueError("좌표는 숫자여야 합니다.")

        if not (
            0 <= self.left < self.right <= 1
            and 0 <= self.top < self.bottom <= 1
        ):
            raise ValueError("영역의 좌표나 크기가 올바르지 않습니다.")

    def to_pixels(self, width, height):
        if any(
            type(n) is not int or n <= 0
            for n in (width, height)
        ):
            raise ValueError("이미지 크기는 양의 정수여야 합니다.")

        return (
            floor(self.left * width),
            floor(self.top * height),
            ceil(self.right * width),
            ceil(self.bottom * height),
        )
@dataclass(frozen=True, slots=True)
class PageRegion:
    page: int
    bbox: BBox | None = None

    def __post_init__(self):
        if type(self.page) is not int or self.page < 1:
            raise ValueError("페이지 번호는 1부터 시작합니다.")

        if self.bbox is not None and not isinstance(self.bbox, BBox):
            raise ValueError("영역 좌표의 형식이 올바르지 않습니다.")

@dataclass(frozen=True, slots=True)
class PdfBlock:
    source: DocumentRef
    block_id: str
    kind: str
    regions: tuple[PageRegion, ...]
    section_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.source, DocumentRef):
            raise ValueError("원본 문서 정보가 필요합니다.")

        if not isinstance(self.block_id, str) or not self.block_id.strip():
            raise ValueError("블록 ID가 필요합니다.")

        if not isinstance(self.kind, str) or self.kind not in BLOCK_KINDS:
            raise ValueError("지원하지 않는 블록 유형입니다.")

        if self.section_id is not None and not isinstance(self.section_id, str):
            raise ValueError("목차 ID는 문자열이어야 합니다.")

        if not isinstance(self.regions, tuple) or not self.regions:
            raise ValueError("원본 위치를 하나 이상 지정해 주십시오.")

        if not all(isinstance(r, PageRegion) for r in self.regions):
            raise ValueError("원본 위치의 형식이 올바르지 않습니다.")

@dataclass(frozen=True, slots=True)
class PdfLayout:
    outline: PdfOutline
    blocks: tuple[PdfBlock, ...] = ()

    def __post_init__(self):
        if not isinstance(self.blocks, tuple):
            raise ValueError("블록 목록은 튜플이어야 합니다.")

        sections = {
            s.node_id: s
            for s in self.outline.sections
        }

        seen = set()

        for block in self.blocks:
            if not isinstance(block, PdfBlock):
                raise ValueError("블록의 형식이 올바르지 않습니다.")

            if block.source != self.outline.source:
                raise ValueError("블록의 원본 문서나 버전이 다릅니다.")

            if block.block_id in seen:
                raise ValueError("블록 ID가 중복되었습니다.")

            seen.add(block.block_id)

            section = sections.get(block.section_id)

            if block.section_id is not None and section is None:
                raise ValueError("연결할 목차가 없습니다.")

            for region in block.regions:
                if region.page > len(self.outline.pages):
                    raise ValueError("문서의 페이지 범위를 벗어났습니다.")

                if section and not (
                    section.start_page
                    <= region.page
                    <= section.end_page
                ):
                    raise ValueError("블록이 목차 범위를 벗어났습니다.")

    def blocks_on_page(self, page):
        if (
            type(page) is not int
            or not 1 <= page <= len(self.outline.pages)
        ):
            raise ValueError("페이지 번호가 올바르지 않습니다.")

        return tuple(
            b for b in self.blocks
            if any(r.page == page for r in b.regions)
        )
