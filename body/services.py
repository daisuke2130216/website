"""集計ロジック。ビューはここで作った同じデータを PC用・スマホ用どちらのテンプレートにも渡す。

ここはリクエストも端末も知らない（user と日付だけを受け取る）ので、
テストから直接呼べるし、将来 API を足しても数値がずれない。

用語
  rows   … 日付ごとに体組成・運動・睡眠を1行にまとめたもの（記録が無い日も行を作る）
  変化   … 期間の最初と最後に記録された値の差（体重・体脂肪率・筋肉量）
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from statistics import mean

from .models import BodyComposition, Exercise, Sleep

PERIOD_PRESETS = (30, 90, 180, 365)
DEFAULT_PERIOD = 90
MAX_PERIOD_DAYS = 366 * 3
SLEEP_GOAL_HOURS = 7.0
WEEKDAYS = "月火水木金土日"
KIND_SLOTS = {k: i + 1 for i, (k, _) in enumerate(Exercise.Kind.choices)}


def _f(value):
    return float(value) if value is not None else None


# --------------------------------------------------------------------------- #
# 日別の行
# --------------------------------------------------------------------------- #


def daily_rows(user, start: date, end: date) -> list[dict]:
    """start〜end（両端含む）の各日について1行ずつ返す。"""
    body = {
        b.date: b
        for b in BodyComposition.objects.filter(user=user, date__range=(start, end))
    }
    sleep = dict(Sleep.objects.filter(user=user, date__range=(start, end)).values_list("date", "hours"))
    exercise_by_day: dict[date, list[Exercise]] = defaultdict(list)
    for e in Exercise.objects.filter(user=user, date__range=(start, end)).order_by("date", "created_at"):
        exercise_by_day[e.date].append(e)

    rows = []
    day = start
    while day <= end:
        b = body.get(day)
        ex = exercise_by_day.get(day, [])
        by_kind: dict[str, int] = defaultdict(int)
        for e in ex:
            by_kind[e.kind] += e.minutes
        rows.append(
            {
                "date": day,
                "weekday": WEEKDAYS[day.weekday()],
                "weight": _f(b.weight) if b else None,
                "body_fat": _f(b.body_fat) if b else None,
                "muscle": _f(b.muscle_mass) if b else None,
                "bmi": _f(b.bmi) if b else None,
                "visceral_fat": _f(b.visceral_fat) if b else None,
                "body_water": _f(b.body_water) if b else None,
                "exercises": ex,
                "exercise_minutes": sum(e.minutes for e in ex),
                "exercise_by_kind": dict(by_kind),
                "distance": sum(float(e.distance_km or 0) for e in ex),
                "sleep": _f(sleep.get(day)),
            }
        )
        day += timedelta(days=1)
    return rows


def _first_last(values):
    present = [v for v in values if v is not None]
    if not present:
        return None, None, None
    return present[0], present[-1], present[-1] - present[0] if len(present) > 1 else None


def _avg(values):
    present = [v for v in values if v is not None]
    return mean(present) if present else None


def _diff(a, b):
    return a - b if a is not None and b is not None else None


# --------------------------------------------------------------------------- #
# スマホ向けに使う：今日と直近7日
# --------------------------------------------------------------------------- #


# 「最新の体組成」で表示する項目：(フィールド名, 表示名, 単位, 小数桁, 減るのが良い=down / 増えるのが良い=up / どちらでもない=None)
BODY_METRICS = (
    ("weight", "体重", "kg", 1, "down"),
    ("bmi", "BMI", "", 1, "down"),
    ("body_fat", "体脂肪率", "%", 1, "down"),
    ("muscle_mass", "筋肉量", "kg", 1, "up"),
    ("bone_mass", "推定骨量", "kg", 1, None),
    ("visceral_fat", "内臓脂肪レベル", "", 1, "down"),
    ("bmr", "基礎代謝", "kcal", 0, "up"),
    ("body_age", "体内年齢", "歳", 0, "down"),
    ("body_water", "体水分率", "%", 1, "up"),
)


def today_snapshot(user, today: date) -> dict:
    """今日（無ければ直近）の体組成と、その前の記録との差。"""
    row = daily_rows(user, today, today)[0]
    records = BodyComposition.objects.filter(user=user, date__lte=today, weight__isnull=False)
    latest_body = records.first()
    previous_body = records.filter(date__lt=latest_body.date).first() if latest_body else None
    metrics = []
    for name, label, unit, digits, better in BODY_METRICS:
        value = _f(getattr(latest_body, name)) if latest_body else None
        prev = _f(getattr(previous_body, name)) if previous_body else None
        metrics.append({"name": name, "label": label, "unit": unit, "digits": digits, "better": better,
                        "value": value, "change": _diff(value, prev)})
    return {
        "row": row,
        "latest_body": latest_body,  # 今日の記録が無いときは直近の記録を見せる
        "latest_is_today": bool(latest_body and latest_body.date == today),
        "previous_body": previous_body,
        "metrics": metrics,
        "metric": {m["name"]: m for m in metrics},
        "weight_change": metrics[0]["change"],
    }


def recent_trend(user, today: date, days: int = 7) -> dict:
    """直近 days 日と、その前の同じ日数を比べる。"""
    start = today - timedelta(days=days - 1)
    prev_start = start - timedelta(days=days)
    all_rows = daily_rows(user, prev_start, today)
    prev, rows = all_rows[:days], all_rows[days:]

    w_first, w_last, w_change = _first_last([r["weight"] for r in rows])
    f_first, f_last, f_change = _first_last([r["body_fat"] for r in rows])
    ex_total = sum(r["exercise_minutes"] for r in rows)
    ex_prev = sum(r["exercise_minutes"] for r in prev)
    sleep_avg = _avg([r["sleep"] for r in rows])
    sleep_prev = _avg([r["sleep"] for r in prev])
    return {
        "days": days,
        "rows": rows,
        "weight": {"last": w_last, "change": w_change, "spark": [r["weight"] for r in rows]},
        "body_fat": {"last": f_last, "change": f_change, "spark": [r["body_fat"] for r in rows]},
        "exercise": {
            "total": ex_total,
            "change": ex_total - ex_prev,
            "active_days": sum(1 for r in rows if r["exercise_minutes"]),
            "spark": [r["exercise_minutes"] for r in rows],
        },
        "sleep": {"avg": sleep_avg, "change": _diff(sleep_avg, sleep_prev), "spark": [r["sleep"] for r in rows]},
        "recorded_days": sum(1 for r in rows if r["weight"] is not None),
    }


# --------------------------------------------------------------------------- #
# PC向けに使う：期間の推移・週/月の比較
# --------------------------------------------------------------------------- #


def parse_period(params, today: date) -> dict:
    """GET パラメータから期間を決める。

    ?range=90               … 今日までの90日（プリセット）
    ?start=2026-01-01&end=2026-03-31 … 任意期間
    不正な値は既定（直近90日）に戻す。
    """
    def to_date(text):
        try:
            return date.fromisoformat(text) if text else None
        except ValueError:
            return None

    start, end = to_date(params.get("start")), to_date(params.get("end"))
    if start or end:
        end = end or today
        start = start or end - timedelta(days=DEFAULT_PERIOD - 1)
        if start > end:
            start, end = end, start
        if (end - start).days >= MAX_PERIOD_DAYS:
            start = end - timedelta(days=MAX_PERIOD_DAYS - 1)
        return {"start": start, "end": end, "preset": None, "days": (end - start).days + 1}

    try:
        preset = int(params.get("range", DEFAULT_PERIOD))
    except (TypeError, ValueError):
        preset = DEFAULT_PERIOD
    if preset not in PERIOD_PRESETS:
        preset = DEFAULT_PERIOD
    return {"start": today - timedelta(days=preset - 1), "end": today, "preset": preset, "days": preset}


def chart_series(rows: list[dict]) -> dict:
    """グラフ用の配列。記録の無い日は None（線を途切れさせ、0と誤読させない）。"""
    weights = [r["weight"] for r in rows]
    moving = []
    for i in range(len(rows)):
        window = [w for w in weights[max(0, i - 6): i + 1] if w is not None]
        moving.append(round(mean(window), 2) if window else None)

    kinds = [k for k, _ in Exercise.Kind.choices if any(k in r["exercise_by_kind"] for r in rows)]
    return {
        "labels": [f"{r['date'].month}/{r['date'].day}" for r in rows],
        "dates": [r["date"].isoformat() for r in rows],
        "weight": weights,
        "weight_ma7": moving,
        "body_fat": [r["body_fat"] for r in rows],
        "sleep": [r["sleep"] for r in rows],
        "sleep_goal": SLEEP_GOAL_HOURS,
        "exercise": [
            {
                "kind": k,
                "label": Exercise.Kind(k).label,
                "slot": KIND_SLOTS[k],  # 色番号。種類ごとに固定（期間で色が変わらない）
                "minutes": [r["exercise_by_kind"].get(k, 0) for r in rows],
            }
            for k in kinds
        ],
    }


def period_summary(rows: list[dict]) -> dict:
    w_first, w_last, w_change = _first_last([r["weight"] for r in rows])
    f_first, f_last, f_change = _first_last([r["body_fat"] for r in rows])
    m_first, m_last, m_change = _first_last([r["muscle"] for r in rows])
    weeks = len(rows) / 7
    ex_total = sum(r["exercise_minutes"] for r in rows)
    sleeps = [r["sleep"] for r in rows if r["sleep"] is not None]
    return {
        "weight": {"first": w_first, "last": w_last, "change": w_change},
        "body_fat": {"first": f_first, "last": f_last, "change": f_change},
        "muscle": {"first": m_first, "last": m_last, "change": m_change},
        "exercise_total": ex_total,
        "exercise_per_week": ex_total / weeks if weeks else 0,
        "exercise_days": sum(1 for r in rows if r["exercise_minutes"]),
        "distance_total": sum(r["distance"] for r in rows),
        "sleep_avg": mean(sleeps) if sleeps else None,
        "sleep_short_nights": sum(1 for s in sleeps if s < 6),
        "recorded_days": sum(1 for r in rows if r["weight"] is not None),
        "days": len(rows),
    }


def _group_key(day: date, by: str):
    if by == "week":
        return day - timedelta(days=day.weekday())  # 月曜はじまり
    return day.replace(day=1)


def comparison_table(rows: list[dict], by: str) -> list[dict]:
    """週ごと（by="week"）または月ごと（by="month"）の集計。新しい順。

    「前と比べて」の列は、1つ前の週/月の平均との差。
    """
    groups: dict[date, list[dict]] = defaultdict(list)
    for r in rows:
        groups[_group_key(r["date"], by)].append(r)

    out = []
    previous = None
    for key in sorted(groups):
        g = groups[key]
        weight_avg = _avg([r["weight"] for r in g])
        fat_avg = _avg([r["body_fat"] for r in g])
        sleep_avg = _avg([r["sleep"] for r in g])
        ex_total = sum(r["exercise_minutes"] for r in g)
        first, last = g[0]["date"], g[-1]["date"]
        if by == "week":
            label = f"{key:%m/%d}週"
        else:
            label = f"{key.year}年{key.month}月"
        item = {
            "key": key,
            "label": label,
            "range": f"{first.month}/{first.day}〜{last.month}/{last.day}",
            "days": len(g),
            "partial": len(g) < (7 if by == "week" else _days_in_month(key)),
            "recorded_days": sum(1 for r in g if r["weight"] is not None),
            "weight_avg": weight_avg,
            "weight_diff": _diff(weight_avg, previous["weight_avg"]) if previous else None,
            "fat_avg": fat_avg,
            "fat_diff": _diff(fat_avg, previous["fat_avg"]) if previous else None,
            "muscle_avg": _avg([r["muscle"] for r in g]),
            "exercise_total": ex_total,
            "exercise_diff": ex_total - previous["exercise_total"] if previous else None,
            "exercise_days": sum(1 for r in g if r["exercise_minutes"]),
            "distance": sum(r["distance"] for r in g),
            "sleep_avg": sleep_avg,
            "sleep_diff": _diff(sleep_avg, previous["sleep_avg"]) if previous else None,
        }
        out.append(item)
        previous = item
    return list(reversed(out))


def _days_in_month(first: date) -> int:
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return (nxt - first).days


def recent_days(user, today: date, days: int = 14) -> list[dict]:
    """記録画面の「最近の記録」一覧用。新しい順。"""
    return list(reversed(daily_rows(user, today - timedelta(days=days - 1), today)))
