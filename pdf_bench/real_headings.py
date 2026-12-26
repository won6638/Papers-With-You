import json
import re
import tempfile
import unicodedata

from collections import Counter
from hashlib import file_digest
from pathlib import Path
from unittest.mock import patch

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.pdf_headings import (
    preview_outline,
)


def normalize(title):
    text = unicodedata.normalize(
        "NFKC",
        title,
    )

    text = re.sub(
        r"^\s*\d+(?:\.\d+)*\.?\s+",
        "",
        text,
    )

    return " ".join(
        text.casefold().split()
    )


def score(ref, result):
    gold = Counter(
        (
            normalize(s["title"]),
            s["start_page"],
        )
        for s in ref["sections"]
    )

    found = Counter(
        (
            normalize(s.title),
            s.start_page,
        )
        for s in preview_outline(result).sections
    )

    hits = (gold & found).total()

    return (
        hits,
        found.total(),
        gold.total(),
    )


def main():
    folder = Path(
        "local-verification/di2d"
    )

    path = (
        folder / "pdf_headings_reference_v1.json"
    )

    refs = json.loads(
        path.read_text(
            encoding="utf-8-sig"
        )
    )["documents"]

    files = {}

    for pdf in folder.glob("*.pdf"):
        with pdf.open("rb") as stream:
            digest = file_digest(
                stream,
                "sha256",
            ).hexdigest()

            files[digest] = pdf

    missing = [
        r["file"]
        for r in refs
        if r["sha256"] not in files
    ]

    if missing:
        raise FileNotFoundError(
            "동일한 원본을 찾지 못했습니다.\n"
            + "\n".join(missing)
        )

    totals = {
        "자동": [],
        "규칙": [],
    }

    with tempfile.TemporaryDirectory() as temp:
        app = PapersWithYouApp(
            library_root=Path(temp).resolve()
        )

        for ref in refs:
            pdf = files[ref["sha256"]]

            doc_id = app.import_local_pdf(
                pdf
            )["document_id"]

            auto = app.extract_document_text(
                doc_id,
                infer_headings=True,
            )

            rules = auto

            # 평가 과정에서만 내장 책갈피를 숨긴다.
            if "heading_candidates" not in auto:
                with patch(
                    "PapersWithYou.documents.pdf_text.read_bookmarks",
                    return_value={
                        "sections": [],
                        "issues": [],
                    },
                ):
                    rules = app.extract_document_text(
                        doc_id,
                        infer_headings=True,
                    )

            for mode, result in (
                ("자동", auto),
                ("규칙", rules),
            ):
                row = score(ref, result)

                totals[mode].append(row)

                print(
                    ref["name"],
                    mode,
                    "일치 / 출력 / 기준",
                    row,
                )

    for mode, rows in totals.items():
        hit, found, gold = map(
            sum,
            zip(*rows),
        )

        print(
            mode,
            f"일치 {hit}개 / 출력 {found}개 / 기준 {gold}개",
            f"F1 {2 * hit / (found + gold):.1%}",
        )


if __name__ == "__main__":
    main()
