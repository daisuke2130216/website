from datetime import date, datetime, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from body import services
from body.models import BodyComposition, DailyHealth, Workout

TODAY = date(2026, 11, 28)  # 土曜


def at(day: date, hour: int, minute: int = 0):
    return timezone.make_aware(datetime(day.year, day.month, day.day, hour, minute))


class ConstraintTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a")
        self.other = User.objects.create_user("b")

    def test_body_and_daily_health_are_unique_per_user_and_day(self):
        BodyComposition.objects.create(user=self.user, date=TODAY, weight=70)
        DailyHealth.objects.create(user=self.user, date=TODAY, steps=1000)
        for model, extra in ((BodyComposition, {"bmi": 25}), (DailyHealth, {"steps": 2000})):
            with self.subTest(model=model.__name__), self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.create(user=self.user, date=TODAY, **extra)
        BodyComposition.objects.create(user=self.other, date=TODAY, weight=60)  # 別ユーザーなら同じ日でも可

    def test_workout_is_unique_per_kind_and_start(self):
        Workout.objects.create(user=self.user, kind="屋外 ラン", start=at(TODAY, 6))
        Workout.objects.create(user=self.user, kind="屋外 ウォーキング", start=at(TODAY, 6))  # 種類が違えば可
        with self.assertRaises(IntegrityError), transaction.atomic():
            Workout.objects.create(user=self.user, kind="屋外 ラン", start=at(TODAY, 6))

    def test_fields_other_than_keys_are_optional(self):
        BodyComposition(user=self.user, date=TODAY).full_clean()
        DailyHealth(user=self.user, date=TODAY).full_clean()
        Workout(user=self.user, kind="ヨガ", start=at(TODAY, 7)).full_clean()


class ServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a")
        other = User.objects.create_user("b")
        # 体組成：直近7日（11/22〜11/28）と前週の1件
        for i, w in enumerate([75.0, 74.8, None, 74.4, 74.2, 74.0, 73.6]):  # 11/22〜
            if w is not None:
                BodyComposition.objects.create(user=self.user, date=TODAY - timedelta(days=6 - i),
                                               weight=Decimal(str(w)), body_fat=Decimal("22.0"))
        BodyComposition.objects.create(user=self.user, date=TODAY - timedelta(days=10), weight=Decimal("76.0"))
        # 日次データ：直近7日は 11/27・11/28 の2日、前の7日は 11/20 の1日
        DailyHealth.objects.create(user=self.user, date=TODAY, steps=3000, exercise_min=10, resting_hr=56,
                                   sleep_total_hr=Decimal("7.00"), sleep_core_hr=Decimal("4.00"),
                                   sleep_deep_hr=Decimal("1.00"), sleep_rem_hr=Decimal("1.50"), active_energy_kj=Decimal("4184"))
        DailyHealth.objects.create(user=self.user, date=TODAY - timedelta(days=1), steps=9000, exercise_min=40,
                                   resting_hr=58, sleep_total_hr=Decimal("6.00"))
        DailyHealth.objects.create(user=self.user, date=TODAY - timedelta(days=8), steps=8000, exercise_min=30,
                                   resting_hr=60, sleep_total_hr=Decimal("5.00"))
        Workout.objects.create(user=self.user, kind="屋外 ラン", start=at(TODAY, 6, 37), duration_s=767,
                               distance_km=Decimal("2.13"), avg_hr=Decimal("152.4"), active_energy_kj=Decimal("522.9"))
        Workout.objects.create(user=self.user, kind="屋外 ウォーキング", start=at(TODAY, 0, 30), duration_s=1800)
        # 他人の記録は集計に入らない
        BodyComposition.objects.create(user=other, date=TODAY, weight=50)
        DailyHealth.objects.create(user=other, date=TODAY, steps=99999)
        Workout.objects.create(user=other, kind="屋外 ラン", start=at(TODAY, 6, 37))

    def test_daily_rows(self):
        rows = services.daily_rows(self.user, TODAY - timedelta(days=6), TODAY)
        self.assertEqual(len(rows), 7)
        self.assertIsNone(rows[2]["weight"])
        today = rows[-1]
        self.assertEqual(today["steps"], 3000)
        self.assertEqual(today["active_kcal"], 1000.0)  # 4184 kJ ÷ 4.184
        self.assertEqual(today["workout_count"], 2)  # 0:30 JST の分も今日に入る（タイムゾーンの確認）
        self.assertAlmostEqual(today["workout_km"], 2.13)
        self.assertEqual(today["weekday"], "土")
        self.assertFalse(rows[0]["has_health"])

    def test_today_snapshot(self):
        s = services.today_snapshot(self.user, TODAY)
        self.assertTrue(s["latest_is_today"])
        self.assertAlmostEqual(s["weight_change"], -0.4)
        self.assertEqual([m["name"] for m in s["metrics"]][:3], ["weight", "bmi", "body_fat"])
        self.assertTrue(s["health_is_today"])
        self.assertEqual(s["health"]["steps"], 3000)

    def test_today_snapshot_falls_back_to_latest(self):
        s = services.today_snapshot(self.user, TODAY + timedelta(days=2))
        self.assertFalse(s["latest_is_today"])
        self.assertEqual(s["latest_body"].date, TODAY)
        self.assertFalse(s["health_is_today"])
        self.assertEqual(s["health_date"], TODAY)

    def test_recent_trend(self):
        t = services.recent_trend(self.user, TODAY)
        self.assertAlmostEqual(t["weight"]["change"], -1.4)  # 75.0 → 73.6
        self.assertEqual(t["steps"]["avg"], 6000)  # 記録のある2日の平均（記録の無い日は0扱いしない）
        self.assertEqual(t["steps"]["change"], -2000)  # 前の7日は 8000
        self.assertEqual(t["exercise"]["total"], 50)
        self.assertEqual(t["exercise"]["change"], 20)
        self.assertAlmostEqual(t["sleep"]["avg"], 6.5)
        self.assertAlmostEqual(t["sleep"]["change"], 1.5)
        self.assertEqual(t["resting_hr"]["avg"], 57)

    def test_parse_period(self):
        p = services.parse_period({}, TODAY)
        self.assertEqual((p["days"], p["end"]), (90, TODAY))
        p = services.parse_period({"range": "30"}, TODAY)
        self.assertEqual(p["start"], TODAY - timedelta(days=29))
        self.assertEqual(services.parse_period({"range": "999"}, TODAY)["preset"], 90)
        p = services.parse_period({"start": "2026-11-20", "end": "2026-11-01"}, TODAY)  # 逆順は入れ替え
        self.assertEqual((p["start"], p["end"], p["days"]), (date(2026, 11, 1), date(2026, 11, 20), 20))
        self.assertEqual(services.parse_period({"start": "bad"}, TODAY)["preset"], 90)

    def test_comparison_tables(self):
        rows = services.daily_rows(self.user, date(2026, 11, 9), TODAY)
        weeks = services.comparison_table(rows, "week")
        self.assertEqual([w["label"] for w in weeks], ["11/23週", "11/16週", "11/09週"])
        latest = weeks[0]
        self.assertTrue(latest["partial"])
        self.assertEqual(latest["steps_avg"], 6000)
        self.assertEqual(latest["exercise_total"], 50)
        self.assertEqual(latest["exercise_diff"], 20)  # 前週（11/16〜22）は 11/20 の 30分
        self.assertEqual(latest["workout_count"], 2)
        self.assertAlmostEqual(latest["sleep_diff"], 1.5)
        self.assertAlmostEqual(latest["resting_hr_diff"], -3)
        self.assertIsNone(weeks[-1]["weight_diff"])  # 最初の週は比較対象なし
        months = services.comparison_table(services.daily_rows(self.user, date(2026, 10, 1), TODAY), "month")
        self.assertEqual([m["label"] for m in months], ["2026年11月", "2026年10月"])

    def test_chart_series(self):
        c = services.chart_series(services.daily_rows(self.user, TODAY - timedelta(days=6), TODAY))
        self.assertEqual(len(c["labels"]), 7)
        self.assertIsNone(c["weight"][2])
        self.assertIsNotNone(c["weight_ma7"][2])  # 7日平均は欠けた日も前の値で続く
        self.assertEqual(c["steps"][-1], 3000)
        parts = {p["key"]: p["values"] for p in c["sleep_parts"]}
        self.assertEqual(parts["core"][-1], 4.0)
        self.assertEqual(parts["other"][-1], 0.5)  # 合計7.0 − 内訳6.5
        self.assertEqual(parts["other"][-2], 6.0)  # 内訳の無い日は合計がまるごと「内訳なし」
        self.assertIsNone(parts["other"][0])

    def test_workout_list_converts_kj_to_kcal(self):
        wl = services.workout_list(self.user, TODAY - timedelta(days=6), TODAY)
        self.assertEqual(wl["total"], 2)
        first = wl["items"][0]  # 新しい順
        self.assertEqual(first["kind"], "屋外 ラン")
        self.assertEqual(first["active_kcal"], 125.0)  # 522.9 kJ ÷ 4.184 = 124.97…
        self.assertIsNone(wl["items"][1]["active_kcal"])

    def test_period_summary(self):
        s = services.period_summary(services.daily_rows(self.user, TODAY - timedelta(days=13), TODAY))
        self.assertAlmostEqual(s["weight"]["change"], 73.6 - 76.0)
        self.assertEqual(s["exercise_total"], 80)
        self.assertEqual(s["workout_count"], 2)
        self.assertEqual(s["sleep_short_nights"], 1)
        self.assertEqual(s["health_days"], 3)
