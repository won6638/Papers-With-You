"""PDF 분석 결과와 목차를 연결한다. 원문과 DB를 수정하지 않는다."""

from dataclasses import dataclass
from re import fullmatch


@dataclass(frozen=True, slots=True)
class DocumentRef:
    document_id: str
    family_id: str
    version_number: int
    sha256: str

    def __post_init__(self):
        if not self.document_id.strip() or not self.family_id.strip():
            raise ValueError("문서 ID와 문서 그룹 ID가 필요합니다.")

        if type(self.version_number) is not int or self.version_number < 1:
            raise ValueError("문서 버전 번호가 올바르지 않습니다.")

        if not fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("원본 파일 해시 형식이 올바르지 않습니다.")


@dataclass(frozen=True, slots=True)
class PageInfo:
    number: int
    issues: tuple[str, ...]
    verification_status: str



@dataclass(frozen=True, slots=True)
class Section:
    node_id: str
    title: str
    start_page: int
    end_page: int
    parent_id: str | None = None


@dataclass(frozen=True, slots=True)
class PdfOutline:
    source: DocumentRef
    pages: tuple[PageInfo, ...]
    sections: tuple[Section, ...] = ()

    @classmethod
    def from_extraction(cls, result, sections=None):
        """직접 지정한 목차가 있으면 자동 목차보다 우선한다."""

        if sections is None:
            bookmarks = result.get("bookmarks", {})

            sections = [
                Section(**s)
                for s in bookmarks.get("sections", ())
            ]

        pages = tuple(
            PageInfo(
                p["page_number"],
                tuple(p["issues"]),
                p["verification_status"],
            )
            for p in result["pages"]
        )

        count = result["page_count"]

        if type(count) is not int or count != len(pages):
            raise ValueError("페이지 수가 일치하지 않습니다.")

        source = DocumentRef(
            document_id=result["document_id"],
            family_id=result["family_id"],
            version_number=result["version_number"],
            sha256=result["sha256"],
        )

        return cls(
            source,
            pages,
            tuple(sections),
        )

    def __post_init__(self):
        if not self.pages:
            raise ValueError("페이지가 없습니다.")

        for n, page in enumerate(self.pages, 1):
            if type(page.number) is not int or page.number != n:
                raise ValueError(
                    "페이지 번호가 1부터 연속되어야 합니다."
                )

        # 부모를 먼저 등록한다.
        # 이미 등록된 노드만 부모가 될 수 있다.
        seen = {}

        for node in self.sections:
            if not node.node_id.strip() or not node.title.strip():
                raise ValueError("목차 ID와 제목이 필요합니다.")

            if node.node_id in seen:
                raise ValueError("목차 ID가 중복되었습니다.")

            start = node.start_page
            end = node.end_page

            if (
                type(start) is not int
                or type(end) is not int
                or not 1 <= start <= end <= len(self.pages)
            ):
                raise ValueError(
                    "목차의 페이지 범위가 올바르지 않습니다."
                )

            if node.parent_id is not None:
                parent = seen.get(node.parent_id)

                if parent is None:
                    raise ValueError(
                        "상위 목차를 먼저 등록해 주십시오."
                    )

                if (
                    start < parent.start_page
                    or end > parent.end_page
                ):
                    raise ValueError(
                        "하위 목차가 상위 목차 범위를 벗어났습니다."
                    )

            seen[node.node_id] = node

    def children(self, parent_id=None):
        return tuple(
            s for s in self.sections
            if s.parent_id == parent_id
        )

    def sections_on_page(self, number):
        if (
            type(number) is not int
            or not 1 <= number <= len(self.pages)
        ):
            raise ValueError(
                "페이지 번호가 올바르지 않습니다."
            )

        return tuple(
            s for s in self.sections
            if s.start_page <= number <= s.end_page
        )
