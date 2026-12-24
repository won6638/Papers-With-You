import subprocess
import sys
import tempfile

from collections import Counter
from contextlib import closing
from pathlib import Path
from statistics import median
from time import perf_counter

from .evaluate import check, load_gold


ENGINES = (
    "pypdf",
    "pypdf-layout",
    "pymupdf",
    "pymupdf-sort",
    "pdfplumber",
    "pdfplumber-layout",
    "pdfium",
)


def read(path, engine):
    """선택한 엔진으로 PDF를 읽는다."""

    if engine in ("pypdf", "pypdf-layout"):
        import pypdf

        mode = (
            "layout"
            if engine.endswith("-layout")
            else "plain"
        )

        with path.open("rb") as stream:
            doc = pypdf.PdfReader(
                stream,
                strict=True,
            )

            return [
                page.extract_text(
                    extraction_mode=mode
                )
                for page in doc.pages
            ]

    if engine in ("pymupdf", "pymupdf-sort"):
        import pymupdf

        with pymupdf.open(path) as doc:
            return [
                page.get_text(
                    "text",
                    sort=engine.endswith("-sort"),
                )
                for page in doc
            ]

    if engine in (
        "pdfplumber",
        "pdfplumber-layout",
    ):
        import pdfplumber

        with pdfplumber.open(path) as doc:
            texts = []

            for page in doc.pages:
                texts.append(
                    page.extract_text(
                        layout=engine.endswith("-layout")
                    )
                )

                page.close()

            return texts

    if engine == "pdfium":
        import pypdfium2

        texts = []

        with closing(
            pypdfium2.PdfDocument(str(path))
        ) as doc:
            for i in range(len(doc)):
                with closing(doc[i]) as page:
                    with closing(
                        page.get_textpage()
                    ) as text:
                        texts.append(
                            text.get_text_bounded()
                        )

        return texts

    raise ValueError(
        f"알 수 없는 추출 방식입니다. {engine}"
    )


def peak_mib():
    """현재 프로세스의 최대 메모리를 측정한다."""

    if sys.platform == "win32":
        import psutil

        return (
            psutil.Process()
            .memory_info()
            .peak_wset
            / (1024 ** 2)
        )

    if sys.platform.startswith("linux"):
        for line in Path(
            "/proc/self/status"
        ).read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(
                    line.split()[1]
                ) / 1024

    import resource

    peak = resource.getrusage(
        resource.RUSAGE_SELF
    ).ru_maxrss

    return peak / (
        1024 ** 2
        if sys.platform == "darwin"
        else 1024
    )


def measure(engine, folder):
    """정확도와 처리 성능을 측정한다."""

    big = folder / "scale.pdf"

    # 대용량 문서 평가
    if big.exists():
        read(folder / "basic.pdf", engine)

        start = perf_counter()

        pages = read(big, engine)

        elapsed = perf_counter() - start

        ok = sum(
            f"{i:04d}" in page
            and "10." in page
            for i, page in enumerate(pages, 1)
        )

        print(
            f"{engine:18} | "
            f"{elapsed:.3f} s | "
            f"{peak_mib():.1f} MiB | "
            f"표식 확인 {ok}/1000쪽 | "
            f"추출 {len(pages)}쪽"
        )

        return

    # 일반 평가
    paths = [
        folder / "basic.pdf",
        folder / "advanced.pdf",
    ]

    def extract():
        return [
            read(path, engine)
            for path in paths
        ]

    # 최초 실행으로 인한 초기화 비용 제외
    pages = extract()

    times = []

    for _ in range(7):
        start = perf_counter()

        pages = extract()

        times.append(
            (perf_counter() - start) * 1000
        )

    peak = peak_mib()

    counts = Counter()
    failures = []

    keys = (
        "expected.json",
        "advanced_expected.json",
    )

    for key, texts in zip(
        keys,
        pages,
        strict=True,
    ):
        for row, text in zip(
            load_gold(key),
            texts,
            strict=True,
        ):
            status, _ = check(row, text)

            counts[status] += 1

            if status == "불일치":
                failures.append(row["case"])

    pairs = (
        (2, 3),
        (5, 6),
        (10, 11),
        (13, 14),
    )

    missed = sum(
        pages[1][a - 1] == pages[1][b - 1]
        for a, b in pairs
    )

    print(
        f"{engine:18} | "
        f"일치 {counts['일치']} | "
        f"불일치 {counts['불일치']} | "
        f"보류 {counts['보류']} | "
        f"구분 실패 {missed}/4 | "
        f"{median(times):.1f} ms | "
        f"{peak:.1f} MiB"
    )

    print(
        "  불일치 항목",
        ", ".join(failures) or "없음",
    )


def make_long(path):
    """대용량 평가용 PDF를 생성한다."""

    from reportlab.pdfgen.canvas import Canvas

    c = Canvas(
        str(path),
        pagesize=(595, 842),
        invariant=1,
    )

    for i in range(1, 1001):
        c.setFont("Helvetica", 12)

        c.drawString(
            40,
            780,
            f"Page {i:04d}",
        )

        for n in range(1, 11):
            line = (
                f"Line {n:02d}. "
                "The measured delay must stay "
                "below 20 ms."
            )

            c.drawString(
                40,
                780 - 20 * n,
                line,
            )

        c.showPage()

    c.save()


def main():
    from . import advanced, generate

    with tempfile.TemporaryDirectory() as folder:
        generate.build_pdf(
            Path(folder) / "basic.pdf"
        )

        advanced.build_pdf(
            Path(folder) / "advanced.pdf"
        )

        if "--long" in sys.argv:
            make_long(
                Path(folder) / "scale.pdf"
            )

        for engine in ENGINES:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pdf_bench.compare",
                    engine,
                    folder,
                ],
                check=True,
            )


if __name__ == "__main__":
    if sys.argv[1:] in ([], ["--long"]):
        main()

    elif (
        len(sys.argv) == 3
        and sys.argv[1] in ENGINES
    ):
        measure(
            sys.argv[1],
            Path(sys.argv[2]),
        )

    else:
        raise SystemExit(
            "선택할 수 있는 옵션은 --long입니다."
        )
