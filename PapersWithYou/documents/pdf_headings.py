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

def _add_run(runs, small_caps, text, cm, tm, name, pt):
    # 수평 텍스트만 사용한다.
    # 좌표를 확신할 수 없으면 연결을 끊는다.
    raw = text.strip("\r\n")

    if (
        not name
        or pt <= 0
        or len(raw) > 90
        or len(raw.splitlines()) != 1
        or cm[1]
        or cm[2]
        or tm[1]
        or tm[2]
        or min(cm[0], cm[3], tm[0], tm[3]) <= 0
    ):
        runs.append(None)
        return

    x = tm[4] * cm[0] + cm[4]
    y = tm[5] * cm[3] + cm[5]

    prev = runs[-1] if runs else None

    if (
        prev
        and prev[1] == name
        and abs(prev[4] - y) < 0.5
    ):
        old, _, size, left, _ = prev

        if len(old) + len(raw) > 90:
            runs[-1] = None
            return

        # 작은 대문자로 표현된 분리된 낱말을 기록한다.
        if (
            pt < 0.9 * size
            and re.search(r"\b[A-Z]$", old)
            and re.fullmatch(r" [A-Z]{3,}", raw)
        ):
            small_caps.add(old[-1] + raw)

        runs[-1] = (
            old + raw,
            name,
            max(size, pt),
            left,
            y,
        )

    else:
        runs.append((
            raw,
            name,
            pt,
            x,
            y,
        ))

def _wrapped_marks(runs, text, marked, body):
    lines = [
        _clean(s)
        for s in text.splitlines()
    ]

    pairs = Counter(
        zip(lines, lines[1:])
    )

    for first, second in zip(
        runs,
        runs[1:],
    ):
        if not first or not second:
            continue

        a, font, size, x, y = first
        b, other, pt, x2, y2 = second

        a = _clean(a)
        b = _clean(b)

        match = NUMBER.fullmatch(a)

        if (
            not match
            or not b
            or match[2] in UNITS
            or pairs[a, b] != 1
        ):
            continue

        if a not in marked and not (
            body > 0
            and size >= body * 1.10
        ):
            continue

        if (
            font != other
            or abs(size - pt) > 0.3
        ):
            continue

        # 수직 간격 검사
        if not (
            0.8 * size <= y - y2 <= 1.6 * size
        ):
            continue

        # 들여쓰기 및 다른 단으로의 이동 검사
        if not (
            0.6 * size <= x2 - x <= 4 * size
        ):
            continue

        if (
            len(a) + len(b) + 1 > 90
            or match[2].casefold() in KNOWN
            or not match[2][0].isalpha()
            or RUN_IN.match(a)
            or re.match(
                r"(?i)(figure|table|fig\.)\s+\d",
                b,
            )
            or a.endswith(
                (".", "!", "?", "。", "-")
            )
            or not b[0].isalpha()
            or b.endswith(
                (".", "!", "?", "。", ":")
            )
            or b.casefold() in KNOWN
            or NUMBER.fullmatch(b)
            or LEADER.search(a)
            or LEADER.search(b)
            or "\ufffd" in a + b
        ):
            continue

        yield a, b

def _repair_spaces(line, words, small_caps):
    def merge(match):
        left, right = match.groups()

        joined = left + right

        if len(left) == 1 and joined in words:
            return joined

        if left.title() + right.title() in words:
            return joined

        if (
            left not in {"A", "I"}
            and match[0] in small_caps
        ):
            return joined

        return match[0]

    def hyphen(match):
        joined = match[0].replace(" ", "")

        return (
            joined
            if joined.lower() in words
            else match[0]
        )

    line = re.sub(
        r"\b([A-Z]+) ([A-Z]{2,})\b",
        merge,
        line,
    )

    return re.sub(
        r"\b[A-Z]+ -[A-Z]+\b",
        hyphen,
        line,
    )

def _heading_view(text, marked, wraps, small_caps):
    if not wraps and not marked:
        return text

    words = set(
        re.findall(
            r"\b[A-Za-z]{3,}\b",
            text,
        )
    )

    words.update(
        w.upper()
        for w in list(words)
    )

    words.update(
        re.findall(
            r"\b[a-z]+-[a-z]+\b",
            text.lower(),
        )
    )

    lines = [
        _clean(s)
        for s in text.splitlines()
    ]

    view = []
    changed = False
    i = 0

    while i < len(lines):
        line = lines[i]
        i += 1

        wrapped = (
            i < len(lines)
            and (line, lines[i]) in wraps
        )

        if wrapped:
            line += " " + lines[i]
            i += 1

        if wrapped or line in marked:
            fixed = _repair_spaces(
                line,
                words,
                small_caps if wrapped else (),
            )

            if wrapped or fixed != line:
                changed = True
                marked.add(fixed)
                line = fixed

        view.append(line)

    return (
        "\n".join(view)
        if changed
        else text
    )

def styled_text(page):
    text, marked, _ = analyze_heading_page(page)

    return text, marked


def analyze_heading_page(page):
    sizes = Counter()
    fonts = Counter()
    parts = []
    runs = []
    small_caps = set()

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

        _add_run(
            runs,
            small_caps,
            text,
            cm,
            tm,
            name,
            pt,
        )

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

    wraps = set(
        _wrapped_marks(
            runs,
            text,
            marked,
            body,
        )
    )

    view = _heading_view(
        text,
        marked,
        wraps,
        small_caps,
    )

    return text, marked, view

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
    # 사용자가 직접 지정한 목차를 최우선으로 적용한다.
    if sections is not None:
        return PdfOutline.from_extraction(
            result,
            sections,
        )

    bookmarks = result.get("bookmarks")

    if (
        bookmarks is not None
        and not bookmarks["issues"]
    ):
        if "heading_merge" in result:
            sections = [
                Section(**s)
                for s in result["heading_merge"]["sections"]
            ]

        elif not bookmarks["sections"]:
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
