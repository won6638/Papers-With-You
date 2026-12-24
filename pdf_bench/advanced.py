from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas


def build_pdf(path):
    c = Canvas(
        str(path),
        pagesize=(360, 140),
        invariant=1,
    )

    def put(x, y, text, size=24, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, y, text)

    # 1. 중첩 지수
    put(30, 40, "2", 30)
    put(47, 56, "3", 22)
    put(60, 68, "2", 16)
    put(70, 77, "2", 12)

    c.showPage()

    # 2~3. 기록 순서는 유지하고 밑과 진수를 바꾼다.
    base = (64, 50, 14)
    argument = (86, 58, 24)

    for two, eight in (
        (base, argument),
        (argument, base),
    ):
        put(30, 58, "log")

        put(
            two[0],
            two[1],
            "2",
            two[2],
        )

        put(
            eight[0],
            eight[1],
            "8",
            eight[2],
        )

        c.showPage()

    # 4. 시그마
    put(42, 52, "∑", 36, "Symbol")
    put(50, 91, "n", 14)
    put(43, 27, "i=1", 14)
    put(86, 52, "i")

    c.showPage()

    # 5~6. 적분 상한과 하한을 바꾼다.
    for one_y, zero_y in (
        (84, 32),
        (32, 84),
    ):
        put(35, 50, "∫", 43, "Symbol")

        put(61, one_y, "1", 14)
        put(61, zero_y, "0", 14)

        put(85, 52, "x dx")

        c.showPage()

    # 7. 점화식
    put(30, 55, "a")
    put(44, 48, "n+1", 14)
    put(83, 55, "= 2a")
    put(131, 48, "n", 14)

    c.showPage()

    # 8~11. 공백과 좌표 기반 들여쓰기
    indent = c.stringWidth(
        "    ",
        "Courier",
        16,
    )

    def line(y, text, mode):
        x = 20 + (
            indent if mode == "offset" else 0
        )

        prefix = (
            "    " if mode == "spaces" else ""
        )

        put(
            x,
            y,
            prefix + text,
            16,
            "Courier",
        )

    for first, second in (
        ("spaces", "spaces"),
        ("offset", "offset"),
        ("spaces", "offset"),
        ("spaces", "left"),
    ):
        line(95, "if ready:", "left")
        line(70, "run()", first)
        line(45, "save()", second)

        c.showPage()

    # 12. 이미지로만 존재하는 코드
    image = Image.new(
        "RGB",
        (600, 240),
        "white",
    )

    draw = ImageDraw.Draw(image)

    font = ImageFont.load_default(size=32)

    for x, y, text in (
        (0, 10, "if ready:"),
        (76, 60, "run()"),
        (76, 110, "save()"),
    ):
        draw.text(
            (x, y),
            text,
            font=font,
            fill="black",
        )

    c.drawImage(
        ImageReader(image),
        20,
        10,
        300,
        120,
    )

    c.showPage()

    # 13~14. 경계값에서 결과가 달라지는 C 코드
    for op in ("<=", "<"):
        put(
            20,
            60,
            f"if (x {op} 10) accept();",
            16,
            "Courier",
        )

        c.showPage()

    c.save()


def read_modes(path):
    with path.open("rb") as stream:
        pdf = PdfReader(
            stream,
            strict=True,
        )

        return [
            (
                page.extract_text(),
                page.extract_text(
                    extraction_mode="layout"
                ),
            )
            for page in pdf.pages
        ]


if __name__ == "__main__":
    output = Path(
        "local-verification/pdf-advanced-v1.pdf"
    )

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    build_pdf(output)

    print(
        f"평가용 PDF를 생성했습니다. {output.resolve()}"
    )

    modes = read_modes(output)

    for a, b in (
        (2, 3),
        (5, 6),
        (10, 11),
        (13, 14),
    ):
        for i, name in enumerate(("기본", "배치")):
            same = (
                modes[a - 1][i]
                == modes[b - 1][i]
            )

            result = (
                "결과가 같습니다."
                if same
                else "결과가 다릅니다."
            )

            print(
                f"{a}쪽과 {b}쪽 [{name}] {result}"
            )
