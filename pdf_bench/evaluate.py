import ast
import json
import tempfile

from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def load_gold(name):
    """평가용 정답 데이터를 불러온다."""

    data = json.loads(
        (ROOT / name).read_text(
            encoding="utf-8"
        )
    )

    rows = data["pages"]

    if data["version"] != 1:
        raise ValueError(
            "정답 파일 버전을 확인해 주십시오."
        )

    for n, row in enumerate(rows, 1):
        if (
            row["page"] != n
            or not row.get("case")
        ):
            raise ValueError(
                f"{name}의 {n}쪽 정보를 확인해 주십시오."
            )

    return rows


def compare(actual, expected, reason):
    """실제 결과와 정답을 비교한다."""

    return (
        "일치" if actual == expected else "불일치",
        reason,
    )


def digits(text):
    """문자열에서 숫자만 순서대로 추출한다."""

    return "".join(
        c for c in text
        if c.isdigit()
    )


def check(row, text):
    """페이지 하나의 추출 결과를 평가한다."""

    case = row["case"]

    flat = " ".join(text.split())

    # 1. 소스 코드 평가
    if "code" in row:
        expected = row["code"]

        # C 코드의 비교 연산자를 포함한 원문 검사
        if case in ("less", "less_equal"):
            return compare(
                text.rstrip("\r\n"),
                expected,
                "C 코드",
            )

        if not flat:
            return "불일치", "코드 누락"

        # Python 구문 구조 비교
        target = ast.dump(
            ast.parse(expected)
        )

        try:
            actual = ast.dump(
                ast.parse(text)
            )

        except SyntaxError:
            return "불일치", "Python 문법 오류"

        return compare(
            actual,
            target,
            "Python 구문 구조",
        )

    facts = row.get("facts", {})

    # 2. 수식 평가
    if (
        "glyphs" in row
        or case in ("scripts", "fraction")
    ):
        if case == "scripts":
            expr = "".join(
                facts["expressions"]
            )

            symbols = (
                expr.replace("^", "")
                .replace("_", "")
            )

        elif case == "fraction":
            symbols = facts["equation"].translate(
                str.maketrans("", "", "()/ ")
            )

        else:
            symbols = row["glyphs"]

        raw = "".join(text.split())

        # 수식에 포함된 문자와 개수 검사
        if Counter(raw) != Counter(symbols):
            return "불일치", "수식 문자 또는 개수"

        # 로그와 적분의 숫자 순서 검사
        if case in (
            "log2",
            "log8",
            "forward",
            "reverse",
        ):
            if digits(raw) != digits(symbols):
                return "불일치", "수식 숫자 순서"

        # 문자가 모두 존재하더라도 구조는 미검증
        return "보류", "수식 구조 미확인"

    # 3. 실제 빈 페이지
    if case == "blank":
        return compare(
            flat,
            "",
            "빈 페이지",
        )

    # 4. 스캔 문서
    if case in ("scan", "scan_footer"):
        expected = (
            facts["body"]
            + " "
            + facts.get("footer", "")
        ).strip()

        return compare(
            flat,
            expected,
            "스캔 본문과 쪽 번호",
        )

    # 5. 표의 행별 대응 관계
    if case == "table":
        lines = [
            line.split()
            for line in text.splitlines()
            if line.strip()
        ]

        target = [
            [facts["header"]]
        ] + [
            [a, str(b)]
            for a, b in facts["rows"]
        ]

        return compare(
            lines,
            target,
            "표의 행별 대응",
        )

    # 6. 일반 본문과 다단 문서
    if case in ("bilingual", "columns"):
        return compare(
            flat,
            " ".join(row["anchors"]),
            "본문 및 읽기 순서",
        )

    # 7. 그래프와 각주
    if case in ("chart", "footnote"):
        if flat != " ".join(row["anchors"]):
            return "불일치", "캡션 또는 각주"

        if case == "chart":
            return "보류", "그래프 내용 미확인"

        return "보류", "각주 반영 합계 미확인"

    raise ValueError(
        f"평가 규칙이 없습니다. {case}"
    )


def report(name, rows, texts):
    """전체 페이지의 평가 결과를 출력한다."""

    if len(rows) != len(texts):
        raise ValueError(
            "PDF와 정답의 페이지 수가 다릅니다."
        )

    counts = Counter()

    print(f"\n[{name}]")

    for row, text in zip(
        rows,
        texts,
        strict=True,
    ):
        status, reason = check(row, text)

        counts[status] += 1

        print(
            f"{row['page']:2}쪽 "
            f"{row['case']} | "
            f"{status} | {reason}"
        )

    print(
        " / ".join(
            f"{s} {counts[s]}쪽"
            for s in ("일치", "불일치", "보류")
        )
    )


def main():
    from . import advanced, generate

    with tempfile.TemporaryDirectory() as folder:
        for name, module, key in (
            (
                "기초",
                generate,
                "expected.json",
            ),
            (
                "고급",
                advanced,
                "advanced_expected.json",
            ),
        ):
            rows = load_gold(key)

            path = (
                Path(folder)
                / key.replace(".json", ".pdf")
            )

            module.build_pdf(path)

            modes = advanced.read_modes(path)

            for i, label in enumerate(
                ("기본", "배치")
            ):
                texts = [
                    pair[i]
                    for pair in modes
                ]

                report(
                    f"{name} / {label}",
                    rows,
                    texts,
                )

                # 서로 다른 원본의 결과가
                # 동일하게 추출되는 문제 확인
                if module is advanced:
                    for a, b in (
                        (2, 3),
                        (5, 6),
                        (10, 11),
                        (13, 14),
                    ):
                        if (
                            texts[a - 1]
                            == texts[b - 1]
                        ):
                            print(
                                f"{a}쪽과 {b}쪽을 "
                                "구분하지 못했습니다."
                            )


if __name__ == "__main__":
    main()
