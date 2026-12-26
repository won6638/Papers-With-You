"""PDF에 내장된 책갈피로 목차 후보를 만든다."""

from dataclasses import asdict, replace

from pypdf.errors import PyPdfError
from pypdf.generic import IndirectObject

from .outline import Section


def read_bookmarks(reader):
    count = len(reader.pages)
    rows = []
    issues = []

    def visit(items, parent=None):
        current = parent

        for item in items:
            if isinstance(item, list):
                visit(item, current)
                continue

            # 잘못된 항목의 자식은 가장 가까운
            # 유효한 조상에 연결한다.
            current = parent
            title = item.title

            if not isinstance(title, str) or not title.strip():
                issues.append("EMPTY_TITLE")
                continue

            if not isinstance(item.page, IndirectObject):
                issues.append("UNRESOLVED_TARGET")
                continue

            index = reader.get_destination_page_number(item)

            if type(index) is not int or not 0 <= index < count:
                issues.append("UNRESOLVED_TARGET")
                continue

            current = f"bm-{len(rows) + 1}"

            rows.append(
                Section(
                    current,
                    title.strip(),
                    index + 1,
                    count,
                    parent,
                )
            )

    try:
        visit(reader.outline)

    except (
        PyPdfError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
    ):
        return {
            "sections": [],
            "issues": ["BOOKMARK_READ_ERROR"],
        }

    # 목차 순서를 임의로 변경하지 않는다.
    if any(
        a.start_page > b.start_page
        for a, b in zip(rows, rows[1:])
    ):
        issues.append("OUT_OF_ORDER")

        return {
            "sections": [],
            "issues": issues,
        }

    # 아직 끝 페이지가 정해지지 않은 항목의
    # 인덱스를 보관한다.
    stack = []

    for i, node in enumerate(rows):
        while (
            stack
            and rows[stack[-1]].node_id != node.parent_id
        ):
            j = stack.pop()

            end = max(
                node.start_page - 1,
                rows[i - 1].start_page,
            )

            rows[j] = replace(
                rows[j],
                end_page=end,
            )

        stack.append(i)

    return {
        "sections": [asdict(s) for s in rows],
        "issues": issues,
    }
