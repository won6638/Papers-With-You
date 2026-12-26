"""책갈피가 없는 논문에서 검토용 목차 후보를 찾는다."""

import re

from collections import Counter
from math import hypot

from .outline import PdfOutline, Section


KNOWN = {
    "abstract",
    "introduction",
    "background",
    "related work",
    "method",
    "methods",
    "methodology",
    "experiments",
    "results",
    "evaluation",
    "analysis",
    "discussion",
    "conclusion",
    "conclusions",
    "references",
    "limitations",
    "appendix",
    "acknowledgments",
    "acknowledgements",
    "acknowledgment",
    "acknowledgement",
    "초록",
    "요약",
    "서론",
    "이론적 배경",
    "관련 연구",
    "연구 방법",
    "실험",
    "실험 결과",
    "결과",
    "고찰",
    "결론",
    "참고문헌",
    "부록",
}


NUMBER = re.compile(
    r"(\d{1,2}(?:\.\d{1,2}){0,3}|[IVX]{1,5}(?=\.))\.?\s+(.+)"
)


LEADER = re.compile(
    r"(?:\.{2,}|…+)\s*\d+\s*$"
)
RUN_IN = re.compile(
    r"(\d{1,2}(?:\.\d{1,2}){2,3} [^.!?。]{1,70}\.) \S"
)

UNITS = {
    "ms",
    "s",
    "kg",
    "Hz",
    "kHz",
    "MHz",
    "GHz",
}


def _parse_heading(line, marked, page_number):
    if LEADER.search(line[-90:]) or "\ufffd" in line:
        return None

    # 본문과 같은 줄에 있는 소제목은
    # 별도 서식 조각일 때만 인정한다.
    inline = RUN_IN.match(line)

    if inline:
        fragment = inline.group(1)

        if fragment not in marked:
            return None

        line = fragment[:-1]

    elif page_number == 1 and line.casefold().startswith(
        ("abstract: ", "초록: ")
    ):
        line = line.split(":", 1)[0]

    if len(line) > 90:
        return None

    match = NUMBER.fullmatch(line)

    label, title = (
        match.groups()
        if match
        else ("", line)
    )

    # 그래프 등에 포함된 측정 단위를 제외한다.
    if label and label[0].isdigit() and title in UNITS:
        return None

    # 첫 글자를 붙인 결과가 기존 제목 사전에
    # 있을 때만 복원한다.
    if label and re.match(r"^[A-Z] [A-Z]{2,}\b", title):
        joined = title[0] + title[2:]

        if joined.casefold() in KNOWN:
            line = line[:-len(title)] + joined
            title = joined

    styled = bool(label) and line in marked

    if (
        title.casefold() not in KNOWN
        and not styled
        and not inline
    ):
        return None

    if (
        not title[0].isalpha()
        or title.endswith(
            (".", "?", "!", "。")
        )
    ):
        return None

    return label, line

def _clean(text):
    return " ".join(text.split())

def styled_text(page):
    sizes = Counter()
    fonts = Counter()
    parts = []

    def collect(text, cm, tm, font, size):
        if not text.strip():
            return

        scale = hypot(
            tm[2] * cm[0] + tm[3] * cm[2],
            tm[2] * cm[1] + tm[3] * cm[3],
        )

        pt = round(
            abs(size) * scale,
            1,
        )

        name = str(
            (font or {}).get("/BaseFont", "")
        ).lower()

        if pt > 0:
            sizes[pt] += len(text.strip())

            if name:
                fonts[name] += len(text.strip())

        for line in text.splitlines():
            line = _clean(line)

            if len(line) > 90:
                continue

            match = NUMBER.fullmatch(line)

            if match:
                parts.append((
                    line,
                    pt,
                    name,
                    "." in match.group(1),
                ))

    text = page.extract_text(
        visitor_text=collect
    ) or ""

    body = (
        sizes.most_common(1)[0][0]
        if sizes
        else 0
    )

    body_font = (
        fonts.most_common(1)[0][0]
        if fonts
        else ""
    )

    marked = set()

    for line, pt, name, is_subsection in parts:
        distinct = (
            is_subsection
            and name
            and body_font
            and name != body_font
            and pt >= body > 0
        )

        large = (
            body > 0
            and pt >= body * 1.10
        )

        if "bold" in name or large or distinct:
            marked.add(line)

    return text, marked

def _lines(page):
    return [
        _clean(s)
        for s in page["text"].splitlines()
        if s.strip()
    ]


def propose_headings(pages, styles):
    edges = Counter()

    for page in pages:
        lines = _lines(page)

        if lines:
            edges.update({
                lines[0],
                lines[-1],
            })

    rows = []
    active = {}

    for page, marked in zip(
        pages,
        styles,
        strict=True,
    ):
        n = page["page_number"]
        lines = _lines(page)

        # 인쇄된 목차 페이지를 제외한다.
        if any(
            s.casefold() in {
                "contents",
                "table of contents",
                "목차",
                "목 차",
            }
            for s in lines[:3]
        ):
            continue

        if sum(
            bool(LEADER.search(s[-90:]))
            for s in lines
        ) >= 2:
            continue

        for i, line in enumerate(lines):

            # 반복되는 머리말과 꼬리말 후보를 제외한다.
            if (
                i in (0, len(lines) - 1)
                and edges[line] >= 3
            ):
                continue

            parsed = _parse_heading(
                line,
                marked,
                n,
            )

            if parsed is None:
                continue

            label, line = parsed

            parent = label.rpartition(".")[0]

            if parent and parent not in active:
                continue

            parent_id = active.get(parent)

            key = f"guess-{len(rows) + 1}"

            rows.append({
                "node_id": key,
                "title": line,
                "start_page": n,
                "end_page": len(pages),
                "parent_id": parent_id,
            })

            # 현재 목차의 조상만 유지한다.
            active = {
                k: v
                for k, v in active.items()
                if label.startswith(k + ".")
            }

            if label:
                active[label] = key

    # 다음 절이 시작되는 페이지에 이전 절의
    # 마지막 문단이 존재할 수 있다.
    stack = []

    for row in rows:
        while (
            stack
            and stack[-1]["node_id"] != row["parent_id"]
        ):
            stack.pop()["end_page"] = row["start_page"]

        stack.append(row)

    return rows

def preview_outline(result, sections=None):
    bookmarks = result.get("bookmarks")

    if (
        sections is None
        and bookmarks is not None
        and not bookmarks["sections"]
        and not bookmarks["issues"]
    ):
        sections = [
            Section(**s)
            for s in result.get(
                "heading_candidates",
                (),
            )
        ]

    return PdfOutline.from_extraction(
        result,
        sections,
    )
