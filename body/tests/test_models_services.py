from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase

from body import services
from body.models import BodyComposition, Exercise, Sleep

TODAY = date(2026, 11, 28)  # 土曜


class ConstraintTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a")
        self.other = User.objects.create_user("b")

    def test_body_and_sleep_are_unique_per_user_and_day(self):
        BodyComposition.objects.create(user=self.user, date=TODAY, weight=70)
        Sleep.objects.create(user=self.user, date=TODAY, hours=7)
        for model, extra in ((BodyComposition, {"bmi": 25}), (Sleep, {"hours": 6})):
            with self.subTest(model=model.__name__), self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.create(user=self.user, date=TODAY, **extra)
        # 別のユーザーなら同じ日でも登録できる
        BodyComposition.objects.create(user=self.other, date=TODAY, weight=60)

    def test_exercise_allows_many_per_day(self):
        Exercise.objects.create(user=self.user, date=TODAY, kind="walk", minutes=30)
        Exercise.objects.create(user=self.user, date=TODAY, kind="walk", minutes=20)
        self.assertEqual(Exercise.objects.filter(user=self.user, date=TODAY).count(), 2)


class ServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a")
        other = User.objects.create_user("b")
        # 直近7日（11/22〜11/28）と前の7日（11/15〜11/21）
        for i, w in enumerate([75.0, 74.8, None, 74.4, 74.2, 74.0, 73.6]):  # 11/22〜
            if w is not None:
                BodyComposition.objects.create(user=self.user, date=TODAY - timedelta(days=6 - i), weight=Decimal(str(w)), body_fat=Decimal("22.0"))
        BodyComposition.objects.create(user=self.user, date=TODAY - timedelta(days=10), weight=Decimal("76.0"))
        Exercise.objects.create(user=self.user, date=TODAY, kind="run", minutes=30, distance_km=Decimal("5"))
        Exercise.objects.create(user=self.user, date=TODAY, kind="walk", minutes=20)
        Exercise.objects.create(user=self.user, date=TODAY - timedelta(days=8), kind="walk", minutes=40)
        Sleep.objects.create(user=self.user, date=TODAY, hours=Decimal("7.0"))
        Sleep.objects.create(user=self.user, date=TODAY - timedelta(days=1), hours=Decimal("6.0"))
        Sleep.objects.create(user=self.user, date=TODAY - timedelta(days=9), hours=Decimal("5.0"))
        # 他人の記録は集計に入らない
        BodyComposition.objects.create(user=other, date=TODAY, weight=50)
        Exercise.objects.create(user=other, date=TODAY, kind="run", minutes=99)

    def test_daily_rows_fill_missing_days(self):
        rows = services.daily_rows(self.user, TODAY - timedelta(days=6), TODAY)
        self.assertEqual(len(rows), 7)
        self.assertIsNone(rows[2]["weight"])
        self.assertEqual(rows[-1]["exercise_minutes"], 50)
        self.assertEqual(rows[-1]["exercise_by_kind"], {"run": 30, "walk": 20})
        self.assertEqual(rows[-1]["distance"], 5.0)
        self.assertEqual(rows[-1]["weekday"], "土")

    def test_body_fields_other_than_date_are_optional(self):
        b = BodyComposition.objects.create(user=self.user, date=TODAY - timedelta(days=30))
        b.full_clean()

    def test_today_snapshot(self):
        s = services.today_snapshot(self.user, TODAY)
        self.assertTrue(s["latest_is_today"])
        self.assertAlmostEqual(s["weight_change"], -0.4)
        self.assertEqual([m["name"] for m in s["metrics"]][:3], ["weight", "bmi", "body_fat"])
        self.assertAlmostEqual(s["metric"]["weight"]["value"], 73.6)
        self.assertIsNone(s["metric"]["bmi"]["value"])
        self.assertEqual(s["row"]["sleep"], 7.0)

    def test_today_snapshot_falls_back_to_latest(self):
        s = services.today_snapshot(self.user, TODAY + timedelta(days=2))
        self.assertFalse(s["latest_is_today"])
        self.assertEqual(s["latest_body"].date, TODAY)

    def test_recent_trend_compares_with_previous_week(self):
        t = services.recent_trend(self.user, TODAY)
        self.assertAlmostEqual(t["weight"]["change"], -1.4)  # 75.0 → 73.6
        self.assertEqual(t["exercise"]["total"], 50)
        self.assertEqual(t["exercise"]["change"], 10)  # 前の7日は40分
        self.assertAlmostEqual(t["sleep"]["avg"], 6.5)
        self.assertAlmostEqual(t["sleep"]["change"], 1.5)
        self.assertEqual(t["recorded_days"], 6)

    def test_parse_period(self):
        p = services.parse_period({}, TODAY)
        self.assertEqual((p["days"], p["end"]), (90, TODAY))
        p = services.parse_period({"range": "30"}, TODAY)
        self.assertEqual(p["start"], TODAY - timedelta(days=29))
        p = services.parse_period({"range": "999"}, TODAY)
        self.assertEqual(p["preset"], 90)
        p = services.parse_period({"start": "2026-11-20", "end": "2026-11-01"}, TODAY)  # 逆順は入れ替え
        self.assertEqual((p["start"], p["end"], p["days"]), (date(2026, 11, 1), date(2026, 11, 20), 20))
        p = services.parse_period({"start": "bad"}, TODAY)
        self.assertEqual(p["preset"], 90)

    def test_weekly_and_monthly_tables(self):
        rows = services.daily_rows(self.user, date(2026, 11, 9), TODAY)
        weeks = services.comparison_table(rows, "week")
        self.assertEqual([w["label"] for w in weeks], ["11/23週", "11/16週", "11/09週"])
        latest = weeks[0]
        self.assertTrue(latest["partial"])  # 月〜土の6日分
        self.assertAlmostEqual(latest["weight_avg"], (74.4 + 74.2 + 74.0 + 73.6 + 74.8) / 5)
        # 前週（11/16〜11/22）は 11/18 の 76.0 と 11/22 の 75.0 → 平均 75.5
        self.assertAlmostEqual(latest["weight_diff"], latest["weight_avg"] - 75.5)
        self.assertEqual(latest["exercise_total"], 50)
        self.assertIsNone(weeks[-1]["weight_diff"])  # 最初の週は比較対象なし
        months = services.comparison_table(services.daily_rows(self.user, date(2026, 10, 1), TODAY), "month")
        self.assertEqual([m["label"] for m in months], ["2026年11月", "2026年10月"])
        self.assertTrue(months[0]["partial"])

    def test_chart_series(self):
        rows = services.daily_rows(self.user, TODAY - timedelta(days=6), TODAY)
        c = services.chart_series(rows)
        self.assertEqual(len(c["labels"]), 7)
        self.assertIsNone(c["weight"][2])
        self.assertIsNotNone(c["weight_ma7"][2])  # 7日平均は欠けた日も前の値で続く
        kinds = {s["kind"]: s for s in c["exercise"]}
        self.assertEqual(set(kinds), {"walk", "run"})
        self.assertEqual(kinds["walk"]["slot"], 1)
        self.assertEqual(kinds["run"]["slot"], 2)

    def test_period_summary(self):
        s = services.period_summary(services.daily_rows(self.user, TODAY - timedelta(days=13), TODAY))
        self.assertAlmostEqual(s["weight"]["change"], 73.6 - 76.0)
        self.assertEqual(s["exercise_total"], 90)
        self.assertEqual(s["sleep_short_nights"], 1)
