"""PDF 내장 책갈피와 추론 목차를 통합한다."""

import re
import unicodedata

from collections import defaultdict


PREFIX = re.compile(
    r"^(\d+(?:\.\d+)*|[IVX]+(?=\.))\.?\s+(.+)$"
)


def _title_parts(title):
    text = unicodedata.normalize(
        "NFKC",
        title,
    )

    text = " ".join(text.split())

    match = PREFIX.fullmatch(text)

    if match:
        return (
            match.group(1),
            match.group(2).casefold(),
        )

    return "", text.casefold()


def merge_headings(bookmarks, candidates, page_count):
    """기존 책갈피를 보존하면서 추론 목차를 보완한다."""

    exact = defaultdict(list)
    names = defaultdict(list)
    numbers = defaultdict(list)

    for index, row in enumerate(bookmarks):
        number, title = _title_parts(row["title"])

        exact[
            title,
            row["start_page"],
        ].append(index)

        names[title].append(index)

        if number:
            numbers[number].append(index)

    rows = []
    sources = {}
    conflicts = []

    # 추론 목차 ID를 통합 목차 ID에 대응시킨다.
    mapping = {
        None: None,
    }

    # 현재 열려 있는 목차의 조상 경로
    active = [None]

    # 이미 추가한 목차를 ID로 조회한다.
    nodes = {}

    seen_rules = set()

    cursor = 0

    def reject(rule, reason, indices=()):
        conflicts.append({
            "reason": reason,
            "candidate": dict(rule),
            "bookmark_ids": [
                bookmarks[i]["node_id"]
                for i in indices
            ],
        })

    def append_node(row, parent, source):
        start = row["start_page"]
        node_id = row["node_id"]

        if node_id in nodes:
            raise ValueError(
                "통합 목차의 ID가 중복되었습니다."
            )

        if parent not in active:
            raise ValueError(
                "통합 목차의 상위 항목이 올바르지 않습니다."
            )

        # 새 항목의 부모에 도달할 때까지
        # 이전 목차의 페이지 범위를 닫는다.
        while active[-1] != parent:
            previous_id = active.pop()

            nodes[previous_id]["end_page"] = max(
                start - 1,
                rows[-1]["start_page"],
            )

        item = {
            **row,
            "parent_id": parent,
            "end_page": page_count,
        }

        rows.append(item)
        nodes[node_id] = item
        active.append(node_id)

        sources[node_id] = {
            "source": source,
            "bookmark_id": (
                node_id
                if source == "bookmark"
                else None
            ),
            "rule_id": (
                node_id
                if source == "rule"
                else None
            ),
        }

    def take_bookmark():
        nonlocal cursor

        row = bookmarks[cursor]

        append_node(
            row,
            row["parent_id"],
            "bookmark",
        )

        cursor += 1

    for rule in candidates:
        rule_id = rule["node_id"]
        start = rule["start_page"]
        original_parent = rule["parent_id"]

        number, title = _title_parts(
            rule["title"]
        )

        # 현재 후보보다 앞쪽에 있는 책갈피를 추가한다.
        while (
            cursor < len(bookmarks)
            and bookmarks[cursor]["start_page"] < start
        ):
            take_bookmark()

        if original_parent not in mapping:
            reject(
                rule,
                "MISSING_PARENT",
            )
            continue

        parent = mapping[original_parent]

        key = (
            title,
            start,
            parent,
        )

        if key in seen_rules:
            reject(
                rule,
                "DUPLICATE_RULE",
            )
            continue

        matches = exact.get(
            (title, start),
            [],
        )

        # 동일한 제목과 페이지를 가진 책갈피가
        # 여러 개라면 임의로 선택하지 않는다.
        if len(matches) > 1:
            reject(
                rule,
                "AMBIGUOUS_MATCH",
                matches,
            )
            continue

        if matches:
            index = matches[0]
            original = bookmarks[index]

            bookmark_number, _ = _title_parts(
                original["title"]
            )

            if (
                number
                and bookmark_number
                and number != bookmark_number
            ):
                reject(
                    rule,
                    "NUMBER_CONFLICT",
                    matches,
                )
                continue

            if original["parent_id"] != parent:
                reject(
                    rule,
                    "PARENT_CONFLICT",
                    matches,
                )
                continue

            if index < cursor:
                reject(
                    rule,
                    "ORDER_CONFLICT",
                    matches,
                )
                continue

            # 해당 책갈피까지 원본 순서대로 추가한다.
            while cursor <= index:
                take_bookmark()

            target_id = original["node_id"]

            mapping[rule_id] = target_id

            sources[target_id]["source"] = "both"
            sources[target_id]["rule_id"] = rule_id

            seen_rules.add(key)

            continue

        # 같은 제목이 다른 페이지에 존재한다.
        if title in names:
            reject(
                rule,
                "PAGE_CONFLICT",
                names[title],
            )
            continue

        # 같은 장절 번호에 다른 제목이 존재한다.
        if number and number in numbers:
            reject(
                rule,
                "TITLE_CONFLICT",
                numbers[number],
            )
            continue

        # 이미 닫힌 부모에게 자식을 추가하지 않는다.
        if parent not in active:
            reject(
                rule,
                "CLOSED_PARENT",
            )
            continue

        # 다음 책갈피가 필요로 하는 부모를
        # 현재 후보가 먼저 닫아 버리는지 검사한다.
        if cursor < len(bookmarks):
            next_parent = bookmarks[cursor]["parent_id"]

            if (
                next_parent not in active
                or active.index(parent)
                < active.index(next_parent)
            ):
                reject(
                    rule,
                    "STRUCTURE_CONFLICT",
                    [cursor],
                )
                continue

        append_node(
            rule,
            parent,
            "rule",
        )

        mapping[rule_id] = rule_id

        seen_rules.add(key)

    # 추론 엔진이 발견하지 못한 책갈피도 보존한다.
    while cursor < len(bookmarks):
        take_bookmark()

    return {
        "sections": rows,
        "sources": sources,
        "conflicts": conflicts,
    }
