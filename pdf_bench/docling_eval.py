"""Docling PDF 구조 분석 및 OCR 비교 평가."""

import argparse
import json

from collections import Counter
from pathlib import Path
from time import perf_counter

from docling.datamodel.accelerator_options import (
    AcceleratorDevice,
    AcceleratorOptions,
)
from docling.datamodel.base_models import (
    ConversionStatus,
    InputFormat,
)
from docling.datamodel.pipeline_options import (
    PdfPipelineOptions,
    RapidOcrOptions,
)
from docling.document_converter import (
    DocumentConverter,
    PdfFormatOption,
)
from docling_core.types.doc.document import (
    ContentLayer,
    TableItem,
)

from .compare import peak_mib
from .evaluate import check, load_gold, report


ROOT = (
    Path(__file__).resolve().parents[1]
    / "local-verification"
)


def make_converter(ocr):
    """평가에 사용할 Docling 변환기를 생성한다."""

    options = PdfPipelineOptions(
        accelerator_options=AcceleratorOptions(
            device=AcceleratorDevice.CPU,
            num_threads=4,
        ),
        do_table_structure=True,
        do_ocr=ocr,
        do_code_enrichment=False,
        do_formula_enrichment=False,
        enable_remote_services=False,
    )

    if ocr:
        options.ocr_options = RapidOcrOptions(
            backend="onnxruntime",
            lang=["en"],
        )

    return DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={
            InputFormat.PDF: PdfFormatOption(
                pipeline_options=options
            )
        },
    )


def table_text(item):
    """표의 셀을 행과 열 순서에 맞게 정렬한다."""

    rows = [
        []
        for _ in range(item.data.num_rows)
    ]

    cells = sorted(
        item.data.table_cells,
        key=lambda c: (
            c.start_row_offset_idx,
            c.start_col_offset_idx,
        ),
    )

    for cell in cells:
        rows[cell.start_row_offset_idx].append(
            cell.text
        )

    return "\n".join(
        " ".join(row)
        for row in rows
    )


def project(doc, count):
    """구조화된 문서를 페이지별 평가 문자열로 변환한다."""

    pages = {
        n: []
        for n in range(1, count + 1)
    }

    if set(doc.pages) != set(pages):
        raise ValueError(
            "PDF 페이지 번호와 정답이 일치하지 않습니다."
        )

    layers = {
        ContentLayer.BODY,
        ContentLayer.FURNITURE,
    }

    for item, _ in doc.iterate_items(
        traverse_pictures=True,
        included_content_layers=layers,
    ):
        if isinstance(item, TableItem):
            text = table_text(item)
        else:
            text = getattr(item, "text", "")

        if not text:
            continue

        numbers = {
            p.page_no
            for p in item.prov
        }

        if len(numbers) != 1:
            raise ValueError(
                "페이지를 특정할 수 없습니다. "
                f"{item.self_ref}"
            )

        pages[numbers.pop()].append(text)

    return [
        "\n".join(parts)
        for parts in pages.values()
    ]


def run(ocr):
    """Docling 변환 및 정답 비교를 실행한다."""

    label = "ocr" if ocr else "base"

    out = ROOT / "docling" / label

    out.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(
        "Docling 모델을 준비하고 있습니다. "
        f"모드={label}"
    )

    start = perf_counter()

    converter = make_converter(ocr)

    converter.initialize_pipeline(
        InputFormat.PDF
    )

    print(
        f"초기화에 {perf_counter() - start:.2f}초가 "
        "걸렸습니다."
    )

    counts = Counter()

    for name, key in (
        (
            "pdf-bench-v1",
            "expected.json",
        ),
        (
            "pdf-advanced-v1",
            "advanced_expected.json",
        ),
    ):
        gold = load_gold(key)

        source = ROOT / f"{name}.pdf"

        start = perf_counter()

        result = converter.convert(source)

        elapsed = perf_counter() - start

        if result.status != ConversionStatus.SUCCESS:
            raise RuntimeError(
                f"{name} 변환이 완료되지 않았습니다. "
                f"{result.status}"
            )

        doc = result.document

        # 구조화된 원본 분석 결과 보존
        doc.save_as_json(
            out / f"{name}.json"
        )

        # 기존 평가기에 전달할 문자열 생성
        texts = project(
            doc,
            len(gold),
        )

        # 페이지별 추출 결과 보존
        (
            out / f"{name}.pages.json"
        ).write_text(
            json.dumps(
                texts,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        report(
            f"Docling {label} / {name}",
            gold,
            texts,
        )

        counts.update(
            check(row, text)[0]
            for row, text in zip(
                gold,
                texts,
                strict=True,
            )
        )

        if key == "advanced_expected.json":
            pairs = [
                (2, 3),
                (5, 6),
                (10, 11),
                (13, 14),
            ]

            missed = [
                (a, b)
                for a, b in pairs
                if texts[a - 1] == texts[b - 1]
            ]

            print(
                f"구분 실패 {len(missed)}/4 "
                f"| {missed}"
            )

        print(
            f"변환 {elapsed:.2f}초 "
            f"| 표 {len(doc.tables)}개 "
            f"| 그림 {len(doc.pictures)}개"
        )

    print(
        "\n전체",
        " / ".join(
            f"{s} {counts[s]}쪽"
            for s in (
                "일치",
                "불일치",
                "보류",
            )
        ),
    )

    print(
        "프로세스 최대 메모리 "
        f"{peak_mib():.1f} MiB"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--ocr",
        action="store_true",
        help="OCR을 활성화합니다.",
    )

    run(parser.parse_args().ocr)
