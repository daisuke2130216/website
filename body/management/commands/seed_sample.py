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
  - 日次データ（Health Auto Export 形式）：歩数・エクササイズ時間は後半ほど増え、安静時心拍数は下がる。
    睡眠は平日短め・週末長め。今日の分は途中のデータ（歩数が少ない、睡眠のみ）
  - ワークアウト：屋外ウォーキングはほぼ毎日、屋外ランは火木土、筋トレは月水金、HIIT は日曜
  - ときどき測り忘れ（記録の無い日）がある
  日次データとワークアウトは、実物と同じ列名の CSV を作って本番と同じ取り込み処理
  （body/importers/health_export.py）に通す。
"""

import csv
import io
import random
import secrets
from datetime import datetime, timedelta
from datetime import time as dtime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from body.importers import health_export
from body.models import BodyComposition, DailyHealth, Workout

HEIGHT_M = 1.70


def d1(x: float) -> Decimal:
    return Decimal(f"{x:.1f}")


DAILY_HEADER = [
    "日付/時間", "Appleエクササイズ時間 (min)", "VO2 Max (ml/(kg·min))", "アクティブエネルギー (kJ)",
    "アップルスタンドアワー (count)", "ウォーキング + ランニング距離 (km)", "ステップカウント (count)",
    "安静時心拍数 (count/min)", "心拍変動 (ms)", "歩行心拍数平均 (count/min)", "登ったフライト数 (count)",
    "睡眠分析 [Total] (hr)", "睡眠分析 [睡眠中] (hr)", "睡眠分析 [コア] (hr)", "睡眠分析 [深い] (hr)",
    "睡眠分析 [REM] (hr)", "睡眠分析 [起きている] (hr)", "心血管回復 (count/min)",
]
WORKOUT_HEADER = [
    "Workout Type", "Start", "End", "Duration", "アクティブエネルギー (kJ)", "最大心拍数 (count/min)",
    "平均心拍数 (count/min)", "距離 (km)", "平均速度 (km/hr)", "ステップカウント", "場所", "",
]


class Command(BaseCommand):
    help = "動作確認用の体組成・日次データ・ワークアウトのサンプルデータを作成します。"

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
        DailyHealth.objects.filter(user=account).delete()
        Workout.objects.filter(user=account).delete()

        rng = random.Random(seed)
        today = timezone.localdate()
        bodies, daily_lines, workout_lines = [], [], []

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

            daily_lines.append(self._daily_line(rng, day, progress, wd, is_today=day == today))
            workout_lines.extend(self._workout_lines(rng, day, progress, wd, is_today=day == today))

        BodyComposition.objects.bulk_create(bodies)
        # 日次データとワークアウトは、実物と同じ列名の CSV を作って本番と同じ取り込み処理に通す
        daily = health_export.import_daily(account, self._csv(DAILY_HEADER, daily_lines), name="seed-daily.csv")
        workouts = health_export.import_workouts(account, self._csv(WORKOUT_HEADER, workout_lines), name="seed-workouts.csv")

        self.stdout.write(self.style.SUCCESS(
            f"ユーザー「{account.username}」に {days} 日分を作成しました"
            f"（体組成 {len(bodies)} 件・日次データ {daily.created} 件・ワークアウト {workouts.created} 件）。"
        ))
        if generated:
            self.stdout.write(f"ログイン: ユーザー名 {account.username} / パスワード {generated}")
        elif created:
            self.stdout.write(f"ログイン: ユーザー名 {account.username} / 指定したパスワード")

    # ------------------------------------------------------------------ CSV の行を作る

    @staticmethod
    def _csv(header, lines) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(header)
        writer.writerows(lines)
        return buf.getvalue()

    @staticmethod
    def _daily_line(rng, day, progress, wd, is_today):
        """1日分。値は実物と同じく桁の長い小数で出す（取り込み時に丸める）。"""
        ramp = 0.8 + 0.4 * progress
        steps = int(rng.uniform(6500, 11500) * ramp * (0.8 if wd >= 5 else 1))
        exercise = max(5, rng.gauss(38, 14) * ramp)
        if is_today:  # 今日は途中のデータ
            steps, exercise = int(steps * 0.35), exercise * 0.3
        sleep = min(9.5, max(4.5, (7.3 if wd >= 5 else 6.4) + 0.3 * progress + rng.gauss(0, 0.55)))
        deep, rem = sleep * rng.uniform(0.12, 0.18), sleep * rng.uniform(0.19, 0.25)
        core = sleep - deep - rem
        no_watch = rng.random() < 0.06  # 時計を着けずに寝た日：睡眠が空欄
        return [
            f"{day:%Y-%m-%d} 00:00:00",
            f"{exercise:.13f}",
            f"{38.0 + 3.5 * progress + rng.gauss(0, 0.3):.13f}" if rng.random() < 0.3 else "",
            f"{(1400 + steps * 0.17 + exercise * 14) * rng.uniform(0.95, 1.05):.11f}",
            str(rng.randint(9, 14)),
            f"{steps * 0.00072:.13f}",
            str(steps),
            f"{62 - 6 * progress + rng.gauss(0, 1.5):.13f}",
            f"{36 + 9 * progress + rng.gauss(0, 6):.13f}",
            f"{98 - 4 * progress + rng.gauss(0, 2):.13f}",
            str(rng.randint(3, 16)),
            "" if no_watch else f"{sleep:.14f}",
            "" if no_watch else f"{sleep:.14f}",
            "" if no_watch else f"{core:.14f}",
            "" if no_watch else f"{deep:.14f}",
            "" if no_watch else f"{rem:.14f}",
            "" if no_watch else f"{rng.uniform(0.15, 0.6):.14f}",
            "",  # 心血管回復：値が出ない列
        ]

    @staticmethod
    def _workout_lines(rng, day, progress, wd, is_today):
        lines = []

        def add(kind, hour, minutes, km=None, avg_hr=110, steps=None):
            start = datetime.combine(day, dtime(hour, rng.randint(0, 59)))
            seconds = int(minutes * 60 + rng.randint(0, 59))
            end = start + timedelta(seconds=seconds)
            kj = minutes * (35 if km is None else 42) * rng.uniform(0.9, 1.1)
            lines.append([
                kind, f"{start:%Y-%m-%d %H:%M}", f"{end:%Y-%m-%d %H:%M}",
                f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}",
                f"{kj:.12f}", f"{avg_hr + rng.randint(15, 35)}", f"{avg_hr + rng.gauss(0, 4):.12f}",
                f"{km:.12f}" if km else "", f"{km / (seconds / 3600):.12f}" if km else "",
                str(steps) if steps else "", "屋外" if km else "屋内", "",
            ])

        ramp = 0.8 + 0.4 * progress
        if rng.random() < 0.7:
            m = rng.uniform(20, 50) * ramp
            add("屋外 ウォーキング", 7, m, km=m / rng.uniform(11, 13), avg_hr=102, steps=int(m * 105))
        if is_today:
            return lines
        if wd in (1, 3, 5) and rng.random() < 0.45 + 0.4 * progress:
            m = rng.uniform(22, 45) * ramp
            add("屋外 ラン", 6, m, km=m / rng.uniform(5.8, 7.2), avg_hr=145 - 6 * progress, steps=int(m * 165))
        if wd in (0, 2, 4) and rng.random() < 0.5:
            add("機能的筋力トレーニング", 20, rng.uniform(20, 40), avg_hr=112)
        if wd == 6 and rng.random() < 0.3 + 0.5 * progress:
            add("高強度インターバルトレーニング", 9, rng.uniform(12, 25), avg_hr=150)
        return lines
