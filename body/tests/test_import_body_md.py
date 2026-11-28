"""体組成ログ.md の取り込み（body/importers/body_md.py）のテスト。"""

from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from body.importers import body_md
from body.models import BodyComposition

TABLE_ROW = "| 2026-09-18 | 83.0 kg | 28.7 | 26.6% | 57.8 kg | 3.2 kg | 14.0 | 1,720 kcal | 44歳 | 52.1% |"
BULLET_ROW = "* **10/01**: `| 2026-10-01 | 81.4 kg | 28.2 | 25.8% | 57.3 kg | 3.1 kg | 13.5 | 1,702 kcal | 43歳 | 52.4% |`"
BULLET_NO_BACKTICK = "* **10/02**: `| 2026-10-02 | 81.2 kg | 28.1 | 25.7% | 57.3 kg | 3.1 kg | 13.5 | 1,700 kcal | 43歳 | 52.5% |"
ESCAPED_ROW = r"\* \*\*10/03\*\*: \| 2026-10-03 \| 81.0 kg \| 28.0 \| 25.6% \| 57.2 kg \| 3.1 kg \| 13.0 \| 1,698 kcal \| 43歳 \| 52.6% \|"
EMPTY_ROW = "| 2026-09-21 | 未記録 | - | - | - | - | - | - | - | - |"

EXPECTED_0918 = {
    "weight": Decimal("83.0"), "bmi": Decimal("28.7"), "body_fat": Decimal("26.6"), "muscle_mass": Decimal("57.8"),
    "bone_mass": Decimal("3.2"), "visceral_fat": Decimal("14.0"), "bmr": 1720, "body_age": 44, "body_water": Decimal("52.1"),
}


class ParseTests(TestCase):
    """DB を使わない読み取り部分。"""

    def test_format1_table_row(self):
        day, values = body_md.parse_line(TABLE_ROW)
        self.assertEqual(day, date(2026, 9, 18))
        self.assertEqual(values, EXPECTED_0918)

    def test_format2_bullet_with_inline_code(self):
        day, values = body_md.parse_line(BULLET_ROW)
        self.assertEqual(day, date(2026, 10, 1))
        self.assertEqual(values["weight"], Decimal("81.4"))
        self.assertEqual(values["bmr"], 1702)
        self.assertEqual(values["body_water"], Decimal("52.4"))

    def test_format2_without_closing_backtick(self):
        day, values = body_md.parse_line(BULLET_NO_BACKTICK)
        self.assertEqual(day, date(2026, 10, 2))
        self.assertEqual(values["body_water"], Decimal("52.5"))

    def test_markdown_escapes_are_removed(self):
        day, values = body_md.parse_line(ESCAPED_ROW)
        self.assertEqual(day, date(2026, 10, 3))
        self.assertEqual(values["weight"], Decimal("81.0"))
        self.assertEqual(values["visceral_fat"], Decimal("13.0"))

    def test_unrecorded_row_is_all_empty(self):
        day, values = body_md.parse_line(EMPTY_ROW)
        self.assertEqual(day, date(2026, 9, 21))
        self.assertTrue(all(v is None for v in values.values()))

    def test_partially_missing_values(self):
        _, values = body_md.parse_line("| 2026-10-04 | 80.9 kg | 28.0 | 25.6% | 57.2 kg | - | 13.0 | 1,697 kcal | 43歳 | 未記録 |")
        self.assertIsNone(values["bone_mass"])
        self.assertIsNone(values["body_water"])
        self.assertEqual(values["weight"], Decimal("80.9"))

    def test_full_width_characters(self):
        _, values = body_md.parse_line("｜ 2026-09-18 ｜ ８３．０ｋｇ ｜ 28.7 ｜ 26.6％ ｜ 57.8 kg ｜ 3.2 kg ｜ 14.0 ｜ 1,720 kcal ｜ 44歳 ｜ 52.1％ ｜")
        self.assertEqual(values, EXPECTED_0918)

    def test_lines_without_a_date_are_ignored(self):
        for line in ("# 体組成ログ", "| 日付 | 体重 | BMI |", "|---|---|---|", "", "10/01 は計測なし"):
            self.assertIsNone(body_md.parse_line(line))

    def test_unreadable_rows(self):
        cases = {
            "| 2026-10-05 | 80.8 kg | 27.9 |": "列の数",
            "| 2026-10-06 | 八十 kg | 27.9 | 25.5% | 57.1 kg | 3.1 kg | 13.0 | 1,695 kcal | 43歳 | 52.7% |": "数値ではありません",
            "| 2026-02-30 | 80.0 kg | 27.9 | 25.5% | 57.1 kg | 3.1 kg | 13.0 | 1,695 kcal | 43歳 | 52.7% |": "日付が正しくありません",
            "| 2026-10-07 | 800 kg | 27.9 | 25.5% | 57.1 kg | 3.1 kg | 13.0 | 1,695 kcal | 43歳 | 52.7% |": "範囲外",
            "| 2026-10-08 | 80.0 kg | 27.9 | 25.5% | 57.1 kg | 3.1 kg | 13.0 | 1,695.5 kcal | 43歳 | 52.7% |": "整数ではありません",
        }
        for line, reason in cases.items():
            with self.subTest(line=line), self.assertRaisesMessage(ValueError, reason):
                body_md.parse_line(line)

    def test_parse_collects_skipped_lines_with_line_numbers(self):
        text = "\n".join(["# log", TABLE_ROW, "| 2026-10-05 | 80.8 kg |", BULLET_ROW])
        result = body_md.parse(text)
        self.assertEqual([r.date for r in result.rows], [date(2026, 9, 18), date(2026, 10, 1)])
        self.assertEqual(len(result.skipped), 1)
        self.assertEqual(result.skipped[0].line_no, 3)

    def test_duplicate_dates_in_file_use_the_later_line(self):
        later = TABLE_ROW.replace("83.0 kg", "82.5 kg")
        result = body_md.parse(f"{TABLE_ROW}\n{later}")
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(result.rows[0].values["weight"], Decimal("82.5"))
        self.assertEqual(result.duplicates_in_file, [date(2026, 9, 18)])

    def test_decode(self):
        self.assertEqual(body_md.decode("﻿| a |".encode("utf-8")), "| a |")  # BOM 付き UTF-8
        self.assertEqual(body_md.decode("体重".encode("cp932")), "体重")
        with self.assertRaises(body_md.ImportFileError):
            body_md.decode(b"x" * (body_md.MAX_BYTES + 1))


class ImportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("demo", password="pw-123456789")
        self.text = "\n".join(["# 体組成ログ", TABLE_ROW, EMPTY_ROW, BULLET_ROW, BULLET_NO_BACKTICK, ESCAPED_ROW, "| 2026-10-05 | 80.8 kg |"])

    def test_import_counts(self):
        result = body_md.import_text(self.user, self.text)
        self.assertEqual((result.created, result.updated, result.imported), (4, 0, 4))
        self.assertEqual(result.empty_days, [date(2026, 9, 21)])
        self.assertEqual(len(result.skipped), 1)
        self.assertEqual(result.skipped[0].line_no, 7)
        b = BodyComposition.objects.get(user=self.user, date=date(2026, 9, 18))
        self.assertEqual({f: getattr(b, f) for f in body_md.FIELDS}, EXPECTED_0918)

    def test_reimport_is_idempotent(self):
        body_md.import_text(self.user, self.text)
        before = list(BodyComposition.objects.values_list(*body_md.FIELDS))
        result = body_md.import_text(self.user, self.text)
        self.assertEqual((result.created, result.updated, result.changed), (0, 4, 0))
        self.assertEqual(before, list(BodyComposition.objects.values_list(*body_md.FIELDS)))
        self.assertEqual(BodyComposition.objects.count(), 4)

    def test_existing_date_is_overwritten_by_file(self):
        BodyComposition.objects.create(user=self.user, date=date(2026, 9, 18), weight=Decimal("90.0"), bone_mass=Decimal("9.9"))
        result = body_md.import_text(self.user, TABLE_ROW.replace("3.2 kg", "-"))
        self.assertEqual((result.created, result.updated, result.changed), (0, 1, 1))
        b = BodyComposition.objects.get(date=date(2026, 9, 18))
        self.assertEqual(b.weight, Decimal("83.0"))
        self.assertIsNone(b.bone_mass)  # ファイルで空欄なら空欄で上書き（正本はファイル）

    def test_unrecorded_row_does_not_erase_existing_record(self):
        BodyComposition.objects.create(user=self.user, date=date(2026, 9, 21), weight=Decimal("82.0"))
        result = body_md.import_text(self.user, EMPTY_ROW)
        self.assertEqual(result.imported, 0)
        self.assertEqual(BodyComposition.objects.get(date=date(2026, 9, 21)).weight, Decimal("82.0"))

    def test_dry_run_saves_nothing(self):
        result = body_md.import_text(self.user, self.text, dry_run=True)
        self.assertEqual(result.created, 4)
        self.assertFalse(BodyComposition.objects.exists())

    def test_records_belong_to_the_importing_user(self):
        other = User.objects.create_user("other")
        BodyComposition.objects.create(user=other, date=date(2026, 9, 18), weight=Decimal("60.0"))
        body_md.import_text(self.user, TABLE_ROW)
        self.assertEqual(BodyComposition.objects.get(user=other).weight, Decimal("60.0"))
        self.assertEqual(BodyComposition.objects.get(user=self.user).weight, Decimal("83.0"))

    def test_sample_file_in_repository(self):
        sample = Path(__file__).resolve().parents[2] / "samples" / "体組成ログ_サンプル.md"
        result = body_md.import_bytes(self.user, sample.read_bytes())
        self.assertEqual(result.imported, 8)
        self.assertEqual(len(result.empty_days), 1)
        self.assertEqual(len(result.skipped), 2)
        self.assertEqual(result.duplicates_in_file, [date(2026, 9, 22)])


class ImportEntryPointTests(TestCase):
    """アップロード画面と managementコマンドが同じ処理を呼ぶこと。"""

    def setUp(self):
        self.user = User.objects.create_user("demo", password="pw-123456789")
        self.text = f"{TABLE_ROW}\n{BULLET_ROW}\n| 2026-10-05 | 80.8 kg |\n"

    def upload(self, **extra):
        f = SimpleUploadedFile("体組成ログ.md", self.text.encode("utf-8"), content_type="text/markdown")
        return self.client.post(reverse("body:import"), {"file": f, **extra}, headers={"user-agent": "Windows"})

    def test_upload_page(self):
        self.client.force_login(self.user)
        res = self.client.get(reverse("body:import"), headers={"user-agent": "Windows"})
        self.assertTemplateUsed(res, "pc/body/import.html")
        res = self.upload()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context["results"][0].created, 2)
        self.assertContains(res, "読み取れなかった行")
        self.assertContains(res, "列の数")
        self.assertEqual(BodyComposition.objects.filter(user=self.user).count(), 2)

    def test_upload_dry_run_and_missing_file(self):
        self.client.force_login(self.user)
        self.assertEqual(self.upload(dry_run="1").context["results"][0].created, 2)
        self.assertFalse(BodyComposition.objects.exists())
        res = self.client.post(reverse("body:import"), {}, headers={"user-agent": "Windows"})
        self.assertContains(res, "ファイルを選んでください")

    def test_upload_requires_login(self):
        res = self.upload()
        self.assertEqual(res.status_code, 302)
        self.assertFalse(BodyComposition.objects.exists())

    def test_mobile_shows_notice_only(self):
        self.client.force_login(self.user)
        res = self.client.get(reverse("body:import"), headers={"user-agent": "iPhone"})
        self.assertTemplateUsed(res, "mobile/body/import.html")
        self.assertNotContains(res, 'type="file"')

    def test_management_command(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "体組成ログ.md"
            path.write_text(self.text, encoding="utf-8")
            out = StringIO()
            call_command("import_body_md", str(path), stdout=out)  # ユーザーが1人なら --user 省略可
            self.assertIn("新規 2件", out.getvalue())
            self.assertIn("3行目", out.getvalue())
            self.assertEqual(BodyComposition.objects.count(), 2)

            User.objects.create_user("second")
            with self.assertRaisesMessage(CommandError, "--user"):
                call_command("import_body_md", str(path), stdout=StringIO())
            call_command("import_body_md", str(path), user="second", dry_run=True, stdout=StringIO())
            self.assertFalse(BodyComposition.objects.filter(user__username="second").exists())
            with self.assertRaisesMessage(CommandError, "見つかりません"):
                call_command("import_body_md", str(Path(tmp) / "none.md"), user="demo")
