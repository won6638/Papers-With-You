
"""Adapters between legacy Paper records and Document drafts."""

from pathlib import Path

from ..model import Paper
from ..service import validate_paper, validate_pdf
from .model import Document


def prepare_arxiv_document(
    paper: Paper,
    pdf_path: str | Path,
) -> Document:
    """Validate an existing PDF and prepare a Document draft.

    Does not copy files or register the document in SQLite.
    """

    if not isinstance(paper, Paper):
        raise TypeError("paper must be a Paper instance")

    # Verify the paper belongs to the supported arXiv provider.
    validate_paper(paper)

    # Resolve the existing PDF file.
    path = Path(pdf_path).expanduser().resolve(strict=True)

    if not path.is_file():
        raise ValueError("PDF path is not a regular file")

    # Reuse the existing PDF structural validation.
    sha256, size_bytes, _pages = validate_pdf(path)

    title = paper.title.strip() or None

    doc = Document.new(
        original_name=path.name,
        sha256=sha256,
        size_bytes=size_bytes,
        document_type="research_paper",
        title=title,
        source_kind="arxiv",
        source_ref=paper.key,
    )

    evidence = paper.key

    # The document title came from arXiv.
    if title:
        doc.update_metadata(
            "title",
            title,
            method="provider",
            evidence=evidence,
        )

    if paper.authors:
        doc.update_metadata(
            "creators",
            list(paper.authors),
            method="provider",
            evidence=evidence,
        )

    if paper.abstract:
        doc.update_metadata(
            "description",
            paper.abstract,
            method="provider",
            evidence=evidence,
        )

    if paper.categories:
        doc.update_metadata(
            "tags",
            list(paper.categories),
            method="provider",
            evidence=evidence,
        )

    if paper.published:
        doc.update_metadata(
            "issued_at",
            paper.published,
            method="provider",
            evidence=evidence,
        )

    identifiers = {
        "arxiv": paper.paper_id + paper.version,
    }

    if paper.doi:
        identifiers["doi"] = paper.doi

    doc.update_metadata(
        "identifiers",
        identifiers,
        method="provider",
        evidence=evidence,
    )

    return doc.validate()
