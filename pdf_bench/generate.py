from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas


def build_pdf(path):
    pdfmetrics.registerFont(
        UnicodeCIDFont("HYSMyeongJo-Medium")
    )

    c = Canvas(
        str(path),
        pagesize=(420, 260),
        invariant=1,
    )

    def write(x, y, text, size=16, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, y, text)

    # 1. 한글과 영어, 수치와 단위
    write(
        30,
        155,
        "응답 시간은 20밀리초 이하여야 합니다.",
        font="HYSMyeongJo-Medium",
    )

    write(
        30,
        110,
        "Response time must not exceed 20 ms.",
    )

    c.showPage()

    # 2. 일반 숫자, 위첨자, 아래첨자
    write(40, 180, "105")

    write(40, 125, "10")
    write(58, 133, "5", 10)

    write(40, 70, "x")
    write(49, 65, "2", 10)

    c.showPage()

    # 3. 분수선은 그림으로 그린다.
    write(145, 125, "y =")
    write(190, 145, "x + 1")

    c.line(180, 130, 235, 130)

    write(202, 108, "2")

    c.showPage()

    # 4. 첫 행을 병합하고 열 단위로 기록한다.
    c.grid(
        [90, 330],
        [70, 110, 150, 190],
    )

    c.line(210, 70, 210, 150)

    write(192, 164, "Staff")

    write(142, 124, "A")
    write(142, 84, "B")

    write(255, 124, "150")
    write(255, 84, "137")

    c.showPage()

    # 5. 두 단을 행 순서로 번갈아 기록한다.
    c.line(210, 70, 210, 195)

    write(35, 160, "L1. Prepare")
    write(235, 160, "R1. Measure")

    write(35, 110, "L2. Start")
    write(235, 110, "R2. Stop")

    c.showPage()

    # 6. 막대는 이미지, 설명은 텍스트
    chart = Image.new(
        "RGB",
        (240, 120),
        "white",
    )

    draw = ImageDraw.Draw(chart)

    draw.rectangle(
        (35, 60, 95, 109),
        fill="blue",
    )

    draw.rectangle(
        (145, 10, 205, 109),
        fill="red",
    )

    c.drawImage(
        ImageReader(chart),
        90,
        85,
        240,
        120,
    )

    write(
        90,
        60,
        "Figure 1. Response times",
    )

    c.showPage()

    # 7~8. 같은 스캔 이미지에 8쪽만 페이지 번호 추가
    scan = Image.new(
        "RGB",
        (600, 120),
        "white",
    )

    ImageDraw.Draw(scan).text(
        (30, 30),
        "Limit: 20 ms",
        fill="black",
        font=ImageFont.load_default(size=42),
    )

    for number in (7, 8):
        c.drawImage(
            ImageReader(scan),
            60,
            100,
            300,
            60,
        )

        if number == 8:
            write(195, 18, "- 8 -", 11)

        c.showPage()

    # 9. 각주가 합산 대상을 결정한다.
    write(45, 175, "Group A: 150")
    write(45, 135, "Group B: 137 *")

    c.line(45, 75, 280, 75)

    write(
        45,
        55,
        "* Exclude group B from the total.",
        11,
    )

    c.showPage()

    # 10. 실제 빈 페이지
    c.showPage()

    c.save()


if __name__ == "__main__":
    output = Path(
        "local-verification/pdf-bench-v1.pdf"
    )

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    build_pdf(output)

    print(
        f"평가용 PDF를 생성했습니다. {output.resolve()}"
    )
