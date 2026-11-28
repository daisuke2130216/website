"""動作確認用のサンプルデータを入れる。

    python manage.py seed_sample                        # ユーザー demo に180日分（パスワードは表示される）
    python manage.py seed_sample --user taro --password 'xxxx'
    python manage.py seed_sample --days 60 --seed 2

指定ユーザーの既存の記録はいったん削除してから作り直す（他のユーザーの記録には触れない）。
同じ --seed なら同じデータになる。

本番のデータは「体組成ログ.md」から取り込む（import_body_md）。これは画面確認用の仮データ。

データの傾向（グラフで変化が見えるように）
  - 体重 83kg → 約77kg へ緩やかに減少。週末に少し増え、月曜に戻る（身長 170cm 想定で BMI を計算）
  - 体脂肪率 26.6% → 約22%、筋肉量は微増、内臓脂肪レベル・体内年齢は下がり、体水分率は上がる
  - 運動：ウォークはほぼ毎日、ランは火木土、筋トレは月水金、坂ダッシュは日曜。後半ほど量が増える
  - 睡眠：平日は短め、週末は長め
  - ときどき測り忘れ（記録の無い日）がある
"""

import random
import secrets
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from body.models import BodyComposition, Exercise, Sleep

HEIGHT_M = 1.70


def d1(x: float) -> Decimal:
    return Decimal(f"{x:.1f}")


class Command(BaseCommand):
    help = "動作確認用の体組成・運動・睡眠のサンプルデータを作成します。"

    def add_arguments(self, parser):
        parser.add_argument("--user", default="demo", help="データを入れるユーザー名（無ければ作成）")
        parser.add_argument("--password", help="ユーザーのパスワード（新規作成時に省略するとランダム生成して表示）")
        parser.add_argument("--days", type=int, default=180, help="今日を含む過去何日分を作るか")
        parser.add_argument("--seed", type=int, default=1, help="乱数シード")

    @transaction.atomic
    def handle(self, *args, user, password, days, seed, **options):
        User = get_user_model()
        account, created = User.objects.get_or_create(username=user)
        generated = None
        if created or password:
            if not password:
                password = generated = secrets.token_urlsafe(9)
            account.set_password(password)
            account.save()

        BodyComposition.objects.filter(user=account).delete()
        Sleep.objects.filter(user=account).delete()
        Exercise.objects.filter(user=account).delete()

        rng = random.Random(seed)
        today = timezone.localdate()
        bodies, sleeps, exercises = [], [], []

        for i in range(days):
            day = today - timedelta(days=days - 1 - i)
            progress = i / max(days - 1, 1)  # 0 → 1
            wd = day.weekday()

            # 体組成：減量は最初速く、後半ゆるやかに
            trend = 83.0 - 6.0 * (1 - (1 - progress) ** 1.6)
            weekend = {5: 0.25, 6: 0.45, 0: 0.3}.get(wd, 0.0)
            if rng.random() > 0.08:
                weight = trend + weekend + rng.gauss(0, 0.35)
                fat = 26.6 - 4.5 * progress + weekend * 0.5 + rng.gauss(0, 0.45)
                muscle = 57.8 - 0.6 * progress + rng.gauss(0, 0.25)  # 減量中は筋肉量も少し落ちる
                bodies.append(BodyComposition(
                    user=account, date=day,
                    weight=d1(weight),
                    bmi=d1(weight / HEIGHT_M ** 2),
                    body_fat=d1(fat),
                    muscle_mass=d1(muscle),
                    bone_mass=d1(3.2 - 0.1 * progress + rng.gauss(0, 0.03)),
                    visceral_fat=Decimal(f"{round((14.0 - 3.0 * progress + rng.gauss(0, 0.2)) * 2) / 2:.1f}"),
                    bmr=round(1720 - 60 * progress + rng.gauss(0, 8)),
                    body_age=round(44 - 3 * progress + rng.gauss(0, 0.3)),
                    body_water=d1(52.1 + 2.5 * progress + rng.gauss(0, 0.3)),
                ))

            # 睡眠（起床日の日付で記録）
            if rng.random() > 0.05:
                base = 7.4 if wd >= 5 else 6.4
                sleeps.append(Sleep(user=account, date=day, hours=d1(min(10, max(4, base + 0.4 * progress + rng.gauss(0, 0.6))))))

            # 運動：今日はまだ記録が少ない想定（朝のウォークだけ）
            ramp = 0.75 + 0.5 * progress
            if rng.random() < 0.72:
                m = int(rng.uniform(20, 55) * ramp)
                exercises.append(Exercise(user=account, date=day, kind=Exercise.Kind.WALK, minutes=m,
                                          distance_km=Decimal(f"{m / rng.uniform(11, 13):.2f}")))
            if day == today:
                continue
            if wd in (1, 3, 5) and rng.random() < 0.45 + 0.4 * progress:
                m = int(rng.uniform(22, 45) * ramp)
                exercises.append(Exercise(user=account, date=day, kind=Exercise.Kind.RUN, minutes=m,
                                          distance_km=Decimal(f"{m / rng.uniform(5.8, 7.2):.2f}")))
            if wd in (0, 2, 4) and rng.random() < 0.5:
                exercises.append(Exercise(user=account, date=day, kind=Exercise.Kind.STRENGTH,
                                          minutes=int(rng.uniform(20, 40))))
            if wd == 6 and rng.random() < 0.3 + 0.5 * progress:
                exercises.append(Exercise(user=account, date=day, kind=Exercise.Kind.HILL_SPRINT,
                                          minutes=int(rng.uniform(12, 25)), distance_km=Decimal(f"{rng.uniform(1.0, 2.0):.2f}")))

        BodyComposition.objects.bulk_create(bodies)
        Sleep.objects.bulk_create(sleeps)
        Exercise.objects.bulk_create(exercises)

        self.stdout.write(self.style.SUCCESS(
            f"ユーザー「{account.username}」に {days} 日分を作成しました"
            f"（体組成 {len(bodies)} 件・運動 {len(exercises)} 件・睡眠 {len(sleeps)} 件）。"
        ))
        if generated:
            self.stdout.write(f"ログイン: ユーザー名 {account.username} / パスワード {generated}")
        elif created:
            self.stdout.write(f"ログイン: ユーザー名 {account.username} / 指定したパスワード")
