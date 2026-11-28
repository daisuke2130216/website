"""体づくりの記録。

すべての記録はユーザーに紐づく（ログインした本人のデータだけを表示する）。
体組成と睡眠は「1人1日1件」をデータベースの一意制約で保証する。
運動は1日に複数回あり得るので制約なし。

アプリは表示専用。記録の正本はアプリの外のファイルで、取り込みでだけ更新する。
睡眠・運動は Health Auto Export の CSV に合わせて次の段階で作り直す予定（今は旧モデルのまま）。

睡眠の日付 = 起床した日（11/28 の朝に起きたら 11/28 の睡眠）。
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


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


class Sleep(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sleep_records")
    date = models.DateField("日付（起床日）")
    hours = models.DecimalField("睡眠時間 (時間)", max_digits=3, decimal_places=1, validators=_range(0, 24))

    class Meta:
        ordering = ["-date"]
        verbose_name = verbose_name_plural = "睡眠"
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="unique_sleep_per_user_day")]

    def __str__(self):
        return f"{self.date} {self.hours}h"


class Exercise(models.Model):
    class Kind(models.TextChoices):
        WALK = "walk", "ウォーク"
        RUN = "run", "ラン"
        HILL_SPRINT = "hill_sprint", "坂ダッシュ"
        STRENGTH = "strength", "筋トレ"
        BIKE = "bike", "バイク"
        OTHER = "other", "その他"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="exercises")
    date = models.DateField("日付")
    kind = models.CharField("種類", max_length=16, choices=Kind.choices)
    minutes = models.PositiveSmallIntegerField("時間 (分)", validators=[MinValueValidator(1), MaxValueValidator(600)])
    distance_km = models.DecimalField("距離 (km)", max_digits=5, decimal_places=2, null=True, blank=True, validators=_range(0, 300))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "created_at"]
        verbose_name = verbose_name_plural = "運動"
        indexes = [models.Index(fields=["user", "date"])]

    def __str__(self):
        return f"{self.date} {self.get_kind_display()} {self.minutes}分"
