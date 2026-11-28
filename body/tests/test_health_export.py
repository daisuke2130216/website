"""Health Auto Export の取り込み（body/importers/health_export.py）のテスト。

フィクスチャ（fixtures/health/）は実物と同じ列名・架空の値。
"""

import csv
import io
import zipfile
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
from django.utils import timezone

from body.importers import dispatch, health_export
from body.importers.common import ImportFileError
from body.models import DailyHealth, Workout
from body.templatetags.body_tags import kcal

FIXTURES = Path(__file__).parent / "fixtures" / "health"
DAILY_NAME = "HealthAutoExport-2026-11-20-2026-11-22.csv"
WORKOUTS_NAME = "Workouts-20261120_000000-20261122_235959.csv"
DAILY = (FIXTURES / DAILY_NAME).read_bytes()
WORKOUTS = (FIXTURES / WORKOUTS_NAME).read_bytes()


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def export_zip() -> bytes:
    """実物のエクスポートに近い zip：対象2ファイル＋無視すべき詳細ファイル。"""
    return make_zip({
        f"HealthAutoExport/{DAILY_NAME}": DAILY,
        f"HealthAutoExport/{WORKOUTS_NAME}": WORKOUTS,
        "HealthAutoExport/屋外 ラン-心拍数-20261120_063700.csv": "Date/Time,Heart Rate\n2026-11-20 06:37:00,120\n".encode(),
        "HealthAutoExport/屋外 ラン-Route-20261120_063700.gpx": b"<gpx></gpx>",
        "__MACOSX/HealthAutoExport/._" + DAILY_NAME: b"\x00\x05",
    })


def rewrite_csv(data: bytes, transform) -> bytes:
    """CSV を読み、transform(header, rows) で加工して書き戻す（BOM なし）。"""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    header, body = transform(rows[0], rows[1:])
    out = io.StringIO()
    csv.writer(out).writerows([header, *body])
    return out.getvalue().encode("utf-8")


class ValueParsingTests(TestCase):
    def test_numbers(self):
        self.assertEqual(health_export.to_number("7.22695166233513", 2), Decimal("7.23"))
        self.assertEqual(health_export.to_number("35.9999999999999", 1), Decimal("36.0"))
        self.assertEqual(health_export.to_number("9,123", None), 9123)
        self.assertEqual(health_export.to_number("8.5", None), 9)  # 整数項目は四捨五入
        self.assertIsNone(health_export.to_number("", 1))
        self.assertIsNone(health_export.to_number("  ", None))
        with self.assertRaises(ValueError):
            health_export.to_number("abc", 1)

    def test_durations_and_datetimes(self):
        self.assertEqual(health_export.to_seconds("00:12:47"), 767)
        self.assertEqual(health_export.to_seconds("1:02:05"), 3725)
        self.assertEqual(health_export.to_seconds("12:47"), 767)
        moment = health_export.to_datetime("2026-11-27 06:37")
        self.assertEqual(timezone.localtime(moment).strftime("%Y-%m-%d %H:%M %z"), "2026-11-27 06:37 +0900")
        self.assertEqual(health_export.to_datetime("2026-11-21 00:00:00").date(), date(2026, 11, 21))

    def test_kj_to_kcal(self):
        self.assertEqual(health_export.kj_to_kcal(Decimal("4184")), Decimal("1000.0"))
        self.assertEqual(health_export.kj_to_kcal(Decimal("522.9")), Decimal("125.0"))
        self.assertEqual(health_export.kj_to_kcal(100), Decimal("23.9"))
        self.assertIsNone(health_export.kj_to_kcal(None))
        self.assertEqual(kcal(Decimal("2512.3")), "600.5")  # テンプレートの表示用フィルタ
        self.assertEqual(kcal(None), "—")

    def test_csv_kind_by_file_name(self):
        self.assertEqual(health_export.csv_kind(DAILY_NAME), "daily")
        self.assertEqual(health_export.csv_kind("dir/sub/" + WORKOUTS_NAME), "workouts")
        self.assertIsNone(health_export.csv_kind("屋外 ラン-心拍数-20261120.csv"))
        self.assertIsNone(health_export.csv_kind("HealthAutoExport-2026.gpx"))


class DailyImportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("demo")

    def test_single_csv_with_bom(self):
        self.assertTrue(DAILY.startswith(b"\xef\xbb\xbf"))  # フィクスチャは BOM 付き
        result = health_export.import_csv(self.user, DAILY_NAME, DAILY)
        self.assertEqual((result.created, result.updated, len(result.skipped)), (3, 0, 0))
        self.assertIn("2026-11-22", result.notes[0])  # 最終日は途中のデータ

        d = DailyHealth.objects.get(user=self.user, date=date(2026, 11, 20))
        self.assertEqual(d.steps, 9123)
        self.assertEqual(d.exercise_min, Decimal("42.0"))
        self.assertEqual(d.active_energy_kj, Decimal("2512.3"))
        self.assertEqual(d.distance_km, Decimal("6.81"))
        self.assertEqual(d.resting_hr, Decimal("56.3"))
        self.assertEqual(d.hrv_ms, Decimal("41.3"))
        self.assertEqual(d.walking_hr, Decimal("101.5"))
        self.assertEqual(d.sleep_total_hr, Decimal("7.23"))
        self.assertEqual((d.sleep_core_hr, d.sleep_deep_hr, d.sleep_rem_hr, d.sleep_awake_hr),
                         (Decimal("4.31"), Decimal("1.12"), Decimal("1.64"), Decimal("0.31")))
        self.assertEqual((d.flights, d.stand_hours), (8, 12))
        self.assertIsNone(d.vo2max)  # 空欄は NULL
        # 全列が元の文字列のまま残る（個別フィールドに無い列も）
        self.assertEqual(d.raw["睡眠分析 [Total] (hr)"], "7.22695166233513")
        self.assertEqual(d.raw["血中酸素飽和度 (%)"], "96.8")
        self.assertEqual(d.raw["心血管回復 (count/min)"], "")
        self.assertEqual(len(d.raw), 31)

    def test_mostly_blank_row(self):
        health_export.import_csv(self.user, DAILY_NAME, DAILY)
        d = DailyHealth.objects.get(user=self.user, date=date(2026, 11, 22))
        self.assertEqual(d.steps, 2050)
        self.assertIsNone(d.sleep_total_hr)
        self.assertIsNone(d.hrv_ms)
        self.assertEqual(DailyHealth.objects.get(date=date(2026, 11, 21)).vo2max, Decimal("39.1"))

    def test_columns_in_different_order_and_unknown_columns(self):
        def shuffle(header, rows):
            order = list(reversed(range(len(header))))
            header = [header[i] for i in order] + ["新しい指標 (unit)"]
            rows = [[r[i] for i in order] + ["123"] for r in rows]
            return header, rows

        health_export.import_csv(self.user, DAILY_NAME, rewrite_csv(DAILY, shuffle))
        d = DailyHealth.objects.get(user=self.user, date=date(2026, 11, 20))
        self.assertEqual((d.steps, d.sleep_total_hr), (9123, Decimal("7.23")))
        self.assertEqual(d.raw["新しい指標 (unit)"], "123")  # 知らない列も raw には残る

    def test_missing_columns_become_null(self):
        def drop(header, rows):
            keep = [i for i, h in enumerate(header) if not h.startswith("睡眠分析")]
            return [header[i] for i in keep], [[r[i] for i in keep] for r in rows]

        result = health_export.import_csv(self.user, DAILY_NAME, rewrite_csv(DAILY, drop))
        self.assertEqual(result.created, 3)
        d = DailyHealth.objects.get(date=date(2026, 11, 20))
        self.assertIsNone(d.sleep_total_hr)
        self.assertEqual(d.steps, 9123)

    def test_reimport_overwrites_and_is_idempotent(self):
        health_export.import_csv(self.user, DAILY_NAME, DAILY)
        again = health_export.import_csv(self.user, DAILY_NAME, DAILY)
        self.assertEqual((again.created, again.updated, again.changed), (0, 3, 0))
        self.assertEqual(DailyHealth.objects.count(), 3)

        # 途中だった最終日のデータが、次のエクスポートで増えている
        def grow(header, rows):
            i = header.index("ステップカウント (count)")
            rows[-1][i] = "8800"
            return header, rows

        result = health_export.import_csv(self.user, DAILY_NAME, rewrite_csv(DAILY, grow))
        self.assertEqual((result.created, result.updated, result.changed), (0, 3, 1))
        self.assertEqual(DailyHealth.objects.get(date=date(2026, 11, 22)).steps, 8800)

    def test_duplicate_dates_in_file_use_later_row(self):
        def dup(header, rows):
            extra = list(rows[0])
            extra[header.index("ステップカウント (count)")] = "1111"
            return header, rows + [extra]

        result = health_export.import_csv(self.user, DAILY_NAME, rewrite_csv(DAILY, dup))
        self.assertEqual(result.duplicates_in_file, [date(2026, 11, 20)])
        self.assertEqual(DailyHealth.objects.get(date=date(2026, 11, 20)).steps, 1111)

    def test_unreadable_rows_are_skipped(self):
        def broken(header, rows):
            bad_number = list(rows[0])
            bad_number[header.index("ステップカウント (count)")] = "たくさん"
            bad_date = list(rows[1])
            bad_date[0] = "2026-13-40 00:00:00"
            return header, [bad_number, bad_date, rows[2]]

        result = health_export.import_csv(self.user, DAILY_NAME, rewrite_csv(DAILY, broken))
        self.assertEqual(result.created, 1)
        self.assertEqual([s.line_no for s in result.skipped], [2, 3])
        self.assertIn("ステップカウント", result.skipped[0].reason)
        self.assertIn("日時", result.skipped[1].reason)

    def test_wrong_file_is_rejected(self):
        with self.assertRaisesMessage(ImportFileError, "日付/時間"):
            health_export.import_csv(self.user, DAILY_NAME, WORKOUTS)  # 名前は日次だが中身はワークアウト

    def test_dry_run(self):
        result = health_export.import_csv(self.user, DAILY_NAME, DAILY, dry_run=True)
        self.assertEqual(result.created, 3)
        self.assertFalse(DailyHealth.objects.exists())


class WorkoutImportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("demo")

    def test_single_csv(self):
        result = health_export.import_csv(self.user, WORKOUTS_NAME, WORKOUTS)
        self.assertEqual((result.created, len(result.skipped)), (3, 0))
        run = Workout.objects.get(user=self.user, kind="屋外 ラン")
        self.assertEqual(timezone.localtime(run.start).strftime("%Y-%m-%d %H:%M"), "2026-11-20 06:37")
        self.assertEqual(run.duration_s, 767)
        self.assertEqual(run.active_energy_kj, Decimal("522.9"))
        self.assertEqual((run.avg_hr, run.max_hr), (Decimal("152.4"), Decimal("171.0")))
        self.assertEqual(run.distance_km, Decimal("2.13"))
        self.assertEqual(run.avg_speed_kmh, Decimal("10.01"))
        self.assertEqual(run.steps, 2104)
        self.assertEqual(run.raw["場所"], "屋外")
        self.assertNotIn("", run.raw)  # 行末の名前のない列は捨てる
        strength = Workout.objects.get(kind="機能的筋力トレーニング")
        self.assertIsNone(strength.distance_km)

    def test_reimport_overwrites_by_kind_and_start(self):
        health_export.import_csv(self.user, WORKOUTS_NAME, WORKOUTS)

        def edit(header, rows):
            rows[0][header.index("平均心拍数 (count/min)")] = "150"
            return header, rows

        result = health_export.import_csv(self.user, WORKOUTS_NAME, rewrite_csv(WORKOUTS, edit))
        self.assertEqual((result.created, result.updated, result.changed), (0, 3, 1))
        self.assertEqual(Workout.objects.count(), 3)
        self.assertEqual(Workout.objects.get(kind="屋外 ラン").avg_hr, Decimal("150.0"))

    def test_column_order_does_not_matter(self):
        def reorder(header, rows):
            order = sorted(range(len(header)), key=lambda i: header[i])
            return [header[i] for i in order], [[r[i] for i in order] for r in rows]

        health_export.import_csv(self.user, WORKOUTS_NAME, rewrite_csv(WORKOUTS, reorder))
        self.assertEqual(Workout.objects.get(kind="屋外 ラン").duration_s, 767)


class ZipAndDispatchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("demo", password="pw-123456789")

    def test_zip_imports_only_target_csvs(self):
        results, ignored = health_export.import_zip(self.user, export_zip())
        self.assertEqual([r.label for r in results], ["日次データ", "ワークアウト"])
        self.assertEqual([r.created for r in results], [3, 3])
        self.assertEqual(ignored, 3)  # 心拍数の詳細・gpx・macOS の ._ ファイル
        self.assertEqual(DailyHealth.objects.count(), 3)
        self.assertEqual(Workout.objects.count(), 3)
        # zip でも単体 CSV でも同じ結果になる（2回目は上書き・変更なし）
        again = health_export.import_csv(self.user, DAILY_NAME, DAILY)
        self.assertEqual((again.created, again.changed), (0, 0))

    def test_zip_without_target_files(self):
        with self.assertRaisesMessage(ImportFileError, "見つかりません"):
            health_export.import_zip(self.user, make_zip({"other.csv": b"a,b\n1,2\n"}))
        with self.assertRaisesMessage(ImportFileError, "zip として読めません"):
            health_export.import_zip(self.user, b"not a zip")

    def test_dispatch_by_file_type(self):
        self.assertEqual(dispatch.import_upload(self.user, "export.zip", export_zip())[0][0].label, "日次データ")
        self.assertEqual(dispatch.import_upload(self.user, WORKOUTS_NAME, WORKOUTS)[0][0].label, "ワークアウト")
        md = "| 2026-09-18 | 83.0 kg | 28.7 | 26.6% | 57.8 kg | 3.2 kg | 14.0 | 1,720 kcal | 44歳 | 52.1% |".encode()
        self.assertEqual(dispatch.import_upload(self.user, "体組成ログ.md", md)[0][0].label, "体組成ログ")
        with self.assertRaisesMessage(ImportFileError, "対象外の CSV"):
            dispatch.import_upload(self.user, "屋外 ラン-心拍数-20261120.csv", b"a\n1\n")
        with self.assertRaisesMessage(ImportFileError, "対応していない"):
            dispatch.import_upload(self.user, "route.gpx", b"<gpx/>")

    def test_import_page_accepts_zip_csv_and_md_together(self):
        self.client.force_login(self.user)
        files = [
            SimpleUploadedFile("HealthAutoExport.zip", export_zip(), content_type="application/zip"),
            SimpleUploadedFile("体組成ログ.md", "| 2026-09-18 | 83.0 kg | 28.7 | 26.6% | 57.8 kg | 3.2 kg | 14.0 | 1,720 kcal | 44歳 | 52.1% |".encode()),
        ]
        res = self.client.post(reverse("body:import"), {"file": files}, headers={"user-agent": "Windows"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual([r.label for r in res.context["results"]], ["日次データ", "ワークアウト", "体組成ログ"])
        self.assertContains(res, "対象外のファイル 3件")
        self.assertContains(res, DAILY_NAME)

    def test_import_page_dry_run_and_errors(self):
        self.client.force_login(self.user)
        csv_file = SimpleUploadedFile(WORKOUTS_NAME, WORKOUTS, content_type="text/csv")
        res = self.client.post(reverse("body:import"), {"file": csv_file, "dry_run": "1"}, headers={"user-agent": "Windows"})
        self.assertEqual(res.context["results"][0].created, 3)
        self.assertContains(res, "保存していません")
        self.assertFalse(Workout.objects.exists())
        bad = SimpleUploadedFile("route.gpx", b"<gpx/>")
        res = self.client.post(reverse("body:import"), {"file": bad}, headers={"user-agent": "Windows"})
        self.assertContains(res, "対応していない種類")

    def test_management_command(self):
        with TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "HealthAutoExport.zip"
            zip_path.write_bytes(export_zip())
            out = StringIO()
            call_command("import_health_export", str(zip_path), stdout=out)  # ユーザーが1人なら --user 省略可
            self.assertIn("日次データ", out.getvalue())
            self.assertIn("無視しました", out.getvalue())
            self.assertEqual(Workout.objects.count(), 3)

            csv_path = Path(tmp) / DAILY_NAME
            csv_path.write_bytes(DAILY)
            out = StringIO()
            call_command("import_health_export", str(csv_path), user="demo", dry_run=True, stdout=out)
            self.assertIn("試行のみ", out.getvalue())
            with self.assertRaisesMessage(CommandError, "見つかりません"):
                call_command("import_health_export", str(Path(tmp) / "none.zip"), stdout=StringIO())
