"""体づくりの記録。

すべての記録はユーザーに紐づく（ログインした本人のデータだけを表示する）。
体組成と日次データは「1人1日1件」、ワークアウトは「1人・種類・開始日時で1件」を
データベースの一意制約で保証する（取り込み直したときに重複せず上書きになる）。

アプリは表示専用。記録の正本はアプリの外のファイルで、取り込みでだけ更新する。
  体組成            … 体組成ログ.md（body/importers/body_md.py）
  日次データ・運動  … Health Auto Export の CSV（body/importers/health_export.py）
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


def _range(lo, hi):
    return [MinValueValidator(Decimal(str(lo))), MaxValueValidator(Decimal(str(hi)))]


class BodyComposition(models.Model):
    """体組成計の1日分の記録。

    正本はアプリの外にある「体組成ログ.md」。アプリは取り込んで表示するだけ
    （body/importers/body_md.py）。体組成計が測れなかった項目もあるので、日付以外はすべて空欄可。
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="body_records")
    date = models.DateField("日付")
    weight = models.DecimalField("体重 (kg)", max_digits=5, decimal_places=1, null=True, blank=True, validators=_range(20, 300))
    bmi = models.DecimalField("BMI", max_digits=4, decimal_places=1, null=True, blank=True, validators=_range(10, 60))
    body_fat = models.DecimalField("体脂肪率 (%)", max_digits=4, decimal_places=1, null=True, blank=True, validators=_range(1, 70))
    muscle_mass = models.DecimalField("筋肉量 (kg)", max_digits=5, decimal_places=1, null=True, blank=True, validators=_range(5, 150))
    bone_mass = models.DecimalField("推定骨量 (kg)", max_digits=3, decimal_places=1, null=True, blank=True, validators=_range(0.5, 10))
    visceral_fat = models.DecimalField("内臓脂肪レベル", max_digits=3, decimal_places=1, null=True, blank=True, validators=_range(1, 60))
    bmr = models.PositiveSmallIntegerField("基礎代謝 (kcal)", null=True, blank=True)
    body_age = models.PositiveSmallIntegerField("体内年齢 (歳)", null=True, blank=True)
    body_water = models.DecimalField("体水分率 (%)", max_digits=4, decimal_places=1, null=True, blank=True, validators=_range(20, 80))

    class Meta:
        ordering = ["-date"]
        verbose_name = verbose_name_plural = "体組成"
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="unique_body_per_user_day")]

    def __str__(self):
        return f"{self.date} {self.weight if self.weight is not None else '—'}kg"


class DailyHealth(models.Model):
    """Health Auto Export の日次データ（1ユーザー1日1件）。

    正本は iPhone アプリ「Health Auto Export」の CSV（HealthAutoExport-….csv）。
    よく使う列だけ個別のフィールドにし、行の全列は元の文字列のまま raw に残す。
    後で使いたい列が増えても、取り込み直さずに raw から読める。

    date は CSV の「日付/時間」の日付をそのまま使う。睡眠も同じで、
    アプリ側で「起床日」などに日付をずらさない（Health Auto Export の集計日のまま）。
    エネルギーは kJ で保存し、表示するときに kcal に換算する（÷4.184）。
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="daily_health")
    date = models.DateField("日付")
    exercise_min = models.DecimalField("エクササイズ時間 (分)", max_digits=6, decimal_places=1, null=True, blank=True)
    active_energy_kj = models.DecimalField("アクティブエネルギー (kJ)", max_digits=8, decimal_places=1, null=True, blank=True)
    steps = models.PositiveIntegerField("歩数", null=True, blank=True)
    distance_km = models.DecimalField("ウォーキング+ランニング距離 (km)", max_digits=6, decimal_places=2, null=True, blank=True)
    flights = models.PositiveSmallIntegerField("登ったフライト数", null=True, blank=True)
    stand_hours = models.PositiveSmallIntegerField("スタンド時間 (時間)", null=True, blank=True)
    resting_hr = models.DecimalField("安静時心拍数 (bpm)", max_digits=5, decimal_places=1, null=True, blank=True)
    hrv_ms = models.DecimalField("心拍変動 (ms)", max_digits=6, decimal_places=1, null=True, blank=True)
    walking_hr = models.DecimalField("歩行心拍数平均 (bpm)", max_digits=5, decimal_places=1, null=True, blank=True)
    vo2max = models.DecimalField("VO2 Max", max_digits=4, decimal_places=1, null=True, blank=True)
    sleep_total_hr = models.DecimalField("睡眠 合計 (時間)", max_digits=4, decimal_places=2, null=True, blank=True)
    sleep_core_hr = models.DecimalField("睡眠 コア (時間)", max_digits=4, decimal_places=2, null=True, blank=True)
    sleep_deep_hr = models.DecimalField("睡眠 深い (時間)", max_digits=4, decimal_places=2, null=True, blank=True)
    sleep_rem_hr = models.DecimalField("睡眠 REM (時間)", max_digits=4, decimal_places=2, null=True, blank=True)
    sleep_awake_hr = models.DecimalField("睡眠 覚醒 (時間)", max_digits=4, decimal_places=2, null=True, blank=True)
    raw = models.JSONField("元データ（全列）", default=dict, blank=True)

    class Meta:
        ordering = ["-date"]
        verbose_name = verbose_name_plural = "日次の健康データ"
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="unique_daily_health_per_user_day")]

    def __str__(self):
        return f"{self.date} {self.steps or 0}歩"


class Workout(models.Model):
    """Health Auto Export のワークアウト（1回1件）。正本は Workouts-….csv。

    同じワークアウトかどうかは「種類＋開始日時」で判断し、取り込み直すと上書きする。
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="workouts")
    kind = models.CharField("種類", max_length=64)
    start = models.DateTimeField("開始")
    end = models.DateTimeField("終了", null=True, blank=True)
    duration_s = models.PositiveIntegerField("時間 (秒)", null=True, blank=True)
    active_energy_kj = models.DecimalField("アクティブエネルギー (kJ)", max_digits=8, decimal_places=1, null=True, blank=True)
    avg_hr = models.DecimalField("平均心拍数 (bpm)", max_digits=5, decimal_places=1, null=True, blank=True)
    max_hr = models.DecimalField("最大心拍数 (bpm)", max_digits=5, decimal_places=1, null=True, blank=True)
    distance_km = models.DecimalField("距離 (km)", max_digits=6, decimal_places=2, null=True, blank=True)
    avg_speed_kmh = models.DecimalField("平均速度 (km/h)", max_digits=5, decimal_places=2, null=True, blank=True)
    steps = models.PositiveIntegerField("歩数", null=True, blank=True)
    raw = models.JSONField("元データ（全列）", default=dict, blank=True)

    class Meta:
        ordering = ["-start"]
        verbose_name = verbose_name_plural = "ワークアウト"
        constraints = [models.UniqueConstraint(fields=["user", "kind", "start"], name="unique_workout_per_user_kind_start")]
        indexes = [models.Index(fields=["user", "start"])]

    def __str__(self):
        return f"{timezone.localtime(self.start):%Y-%m-%d %H:%M} {self.kind}"
