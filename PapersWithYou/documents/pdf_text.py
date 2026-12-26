"""PDF text extraction and preliminary page checks."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import unicodedata

import pypdf

from .model import Document
from .pdf_bookmarks import read_bookmarks
from .pdf_headings import (
    propose_headings,
    analyze_heading_page,
)
from .pdf_heading_merge import merge_headings

def inspect_page_text(text: str) -> list[str]:
    """Detect preliminary text extraction issues."""

    value = text.strip()

    if not value:
        return ["NO_TEXT"]

    issues = []

    # A page may contain only a page number.
    if re.fullmatch(
        r"[-–—]?\s*\d+\s*[-–—]?",
        value,
    ):
        issues.append(
            "POSSIBLE_PAGE_NUMBER_ONLY"
        )

    # Unicode replacement character.
    if "\ufffd" in value:
        issues.append(
            "REPLACEMENT_CHARACTER"
        )

    # Unicode private-use characters.
    if any(
        unicodedata.category(c) == "Co"
        for c in value
    ):
        issues.append(
            "PRIVATE_USE_CHARACTER"
        )

    return issues


def extract_pdf_pages(
    root: Path,
    document: Document,
) -> list[dict]:
    return extract_pdf_content(
        root,
        document,
    )["pages"]


def extract_pdf_content(
    root: Path,
    document: Document,
    *,
    include_bookmarks=False,
    infer_headings=False,
) -> dict:

    record = document.file

    if record.format != "pdf":
        raise ValueError(
            "PDF 문서만 추출할 수 있습니다."
        )

    root = root.resolve()

    path = (
        root / record.stored_path
    ).resolve(strict=True)

    if (
        not path.is_relative_to(root)
        or not path.is_file()
    ):
        raise ValueError(
            "문서 저장 경로가 올바르지 않습니다."
        )

    # Read the registered PDF.
    with path.open("rb") as stream:
        data = stream.read(
            record.size_bytes + 1
        )

    # Verify the exact bytes that will be parsed.
    if (
        len(data) != record.size_bytes
        or sha256(data).hexdigest() != record.sha256
    ):
        raise ValueError(
            "등록된 원본과 PDF 파일이 일치하지 않습니다."
        )

    pages = []

    with BytesIO(data) as source:
        reader = pypdf.PdfReader(
            source,
            strict=True,
        )

        if reader.is_encrypted:
            raise ValueError(
                "암호화된 PDF는 지원하지 않습니다."
            )

        if not reader.pages:
            raise ValueError(
                "PDF에 페이지가 없습니다."
            )

        bookmarks = None

        if include_bookmarks or infer_headings:
            bookmarks = read_bookmarks(reader)

        use_rules = (
            infer_headings
            and bookmarks is not None
            and not bookmarks["issues"]
        )

        styles = []
        heading_pages = []

        for number, page in enumerate(
            reader.pages,
            start=1,
        ):
            try:
                if use_rules:
                    text, marked, view = (
                        analyze_heading_page(page)
                    )

                    heading_pages.append({
                        "page_number": number,
                        "text": view,
                    })

                    styles.append(marked)

                else:
                    text = page.extract_text() or ""

            except Exception as error:
                raise RuntimeError(
                    f"PDF {number}페이지에서 "
                    "텍스트를 추출하지 못했습니다."
                ) from error

            issues = inspect_page_text(text)

            pages.append({
                "page_number": number,
                "text": text,
                "has_text": bool(text.strip()),
                "issues": issues,
                "verification_status": (
                    "needs_review"
                    if issues
                    else "pending"
                ),
            })

        result = {
            "page_count": len(pages),
            "pages": pages,
        }

        if bookmarks is not None:
            result["bookmarks"] = bookmarks

        if use_rules:
            candidates = propose_headings(
                heading_pages,
                styles,
            )

            if bookmarks["sections"]:
                result["heading_merge"] = (
                    merge_headings(
                        bookmarks["sections"],
                        candidates,
                        len(pages),
                    )
                )

            else:
                result["heading_candidates"] = (
                    candidates
                )

    return result
