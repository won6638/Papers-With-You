import unittest

from pdf_bench.evaluate import (
    check,
    load_gold,
    report,
)


class EvaluationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.basic = load_gold(
            "expected.json"
        )

        cls.advanced = load_gold(
            "advanced_expected.json"
        )

    def test_table(self):
        row = self.basic[3]

        self.assertEqual(
            check(
                row,
                "Staff\nA 150\nB 137",
            )[0],
            "일치",
        )

        # A와 B의 인원수를 서로 교환한다.
        self.assertEqual(
            check(
                row,
                "Staff\nA 137\nB 150",
            )[0],
            "불일치",
        )

    def test_columns(self):
        row = self.basic[4]

        a, b, c, d = row["anchors"]

        # 왼쪽과 오른쪽 단을 번갈아 읽는다.
        wrong = "\n".join(
            [a, c, b, d]
        )

        self.assertEqual(
            check(row, wrong)[0],
            "불일치",
        )

    def test_scan_and_blank(self):
        # 스캔 문서의 본문이 누락된 경우
        self.assertEqual(
            check(self.basic[6], "")[0],
            "불일치",
        )

        # 페이지 번호만 추출된 경우
        self.assertEqual(
            check(self.basic[7], "- 8 -")[0],
            "불일치",
        )

        # 실제 빈 페이지
        self.assertEqual(
            check(self.basic[9], "")[0],
            "일치",
        )

    def test_power_is_unverified(self):
        row = self.advanced[0]

        # 숫자는 모두 있지만 구조는 알 수 없다.
        self.assertEqual(
            check(row, "2322")[0],
            "보류",
        )

        # 숫자 하나가 누락됐다.
        self.assertEqual(
            check(row, "232")[0],
            "불일치",
        )

    def test_integral_bounds(self):
        text = "1\n∫ x dx\n0"

        self.assertEqual(
            check(
                self.advanced[4],
                text,
            )[0],
            "보류",
        )

        # 적분 구간이 반대인 정답과 비교한다.
        self.assertEqual(
            check(
                self.advanced[5],
                text,
            )[0],
            "불일치",
        )

    def test_python_scope(self):
        inside, outside = self.advanced[9:11]

        self.assertEqual(
            check(
                inside,
                inside["code"],
            )[0],
            "일치",
        )

        # save()가 조건문 밖으로 이동한다.
        self.assertEqual(
            check(
                inside,
                outside["code"],
            )[0],
            "불일치",
        )

    def test_invalid_python(self):
        result = check(
            self.advanced[8],
            "if ready:\nrun()",
        )

        self.assertEqual(
            result,
            ("불일치", "Python 문법 오류"),
        )

    def test_c_operator(self):
        a, b = self.advanced[12:14]

        # <= 연산자가 < 연산자로 변경된다.
        self.assertEqual(
            check(a, b["code"])[0],
            "불일치",
        )

    def test_missing_page(self):
        with self.assertRaises(ValueError):
            report(
                "기초",
                self.basic,
                [""] * 9,
            )
