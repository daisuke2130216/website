"""集計ロジック。ビューはここで作った同じデータを PC用・スマホ用どちらのテンプレートにも渡す。

ここはリクエストも端末も知らない（user と日付だけを受け取る）ので、
テストから直接呼べるし、将来 API を足しても数値がずれない。

用語
  rows   … 日付ごとに体組成・日次の健康データ・ワークアウトを1行にまとめたもの（記録が無い日も行を作る）
  変化   … 期間の最初と最後に記録された値の差（体重・体脂肪率・筋肉量）
  エネルギー … DB は kJ。表示用の値はここで kcal（÷4.184）に換算して渡す
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from statistics import mean

from django.utils import timezone

from .importers.health_export import kj_to_kcal
from .models import BodyComposition, DailyHealth, Workout

PERIOD_PRESETS = (30, 90, 180, 365)
DEFAULT_PERIOD = 90
MAX_PERIOD_DAYS = 366 * 3
SLEEP_GOAL_HOURS = 7.0
WEEKDAYS = "月火水木金土日"
WORKOUT_LIST_LIMIT = 100


def _f(value):
    return float(value) if value is not None else None


def _kcal(kj):
    v = kj_to_kcal(kj)
    return float(v) if v is not None else None


def _day_bounds(start: date, end: date):
    tz = timezone.get_current_timezone()
    return (datetime.combine(start, time.min, tz), datetime.combine(end + timedelta(days=1), time.min, tz))


# --------------------------------------------------------------------------- #
# 日別の行
# --------------------------------------------------------------------------- #


def daily_rows(user, start: date, end: date) -> list[dict]:
    """start〜end（両端含む）の各日について1行ずつ返す。"""
    body = {b.date: b for b in BodyComposition.objects.filter(user=user, date__range=(start, end))}
    health = {h.date: h for h in DailyHealth.objects.filter(user=user, date__range=(start, end))}
    workouts_by_day: dict[date, list[Workout]] = defaultdict(list)
    lo, hi = _day_bounds(start, end)
    for w in Workout.objects.filter(user=user, start__gte=lo, start__lt=hi).order_by("start"):
        workouts_by_day[timezone.localtime(w.start).date()].append(w)

    rows = []
    day = start
    while day <= end:
        b, h = body.get(day), health.get(day)
        ws = workouts_by_day.get(day, [])
        rows.append(
            {
                "date": day,
                "weekday": WEEKDAYS[day.weekday()],
                # 体組成
                "weight": _f(b.weight) if b else None,
                "body_fat": _f(b.body_fat) if b else None,
                "muscle": _f(b.muscle_mass) if b else None,
                # 日次の健康データ
                "has_health": h is not None,
                "steps": h.steps if h else None,
                "exercise_min": _f(h.exercise_min) if h else None,
                "active_kcal": _kcal(h.active_energy_kj) if h else None,
                "distance": _f(h.distance_km) if h else None,
                "resting_hr": _f(h.resting_hr) if h else None,
                "hrv": _f(h.hrv_ms) if h else None,
                "sleep": _f(h.sleep_total_hr) if h else None,
                "sleep_core": _f(h.sleep_core_hr) if h else None,
                "sleep_deep": _f(h.sleep_deep_hr) if h else None,
                "sleep_rem": _f(h.sleep_rem_hr) if h else None,
                "sleep_awake": _f(h.sleep_awake_hr) if h else None,
                # ワークアウト
                "workouts": ws,
                "workout_count": len(ws),
                "workout_min": sum((w.duration_s or 0) for w in ws) / 60,
                "workout_km": sum(_f(w.distance_km) or 0 for w in ws),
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


def _sum(values):
    present = [v for v in values if v is not None]
    return sum(present) if present else None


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
    """今日（無ければ直近）の体組成と日次の健康データ。"""
    records = BodyComposition.objects.filter(user=user, date__lte=today, weight__isnull=False)
    latest_body = records.first()
    previous_body = records.filter(date__lt=latest_body.date).first() if latest_body else None
    metrics = []
    for name, label, unit, digits, better in BODY_METRICS:
        value = _f(getattr(latest_body, name)) if latest_body else None
        prev = _f(getattr(previous_body, name)) if previous_body else None
        metrics.append({"name": name, "label": label, "unit": unit, "digits": digits, "better": better,
                        "value": value, "change": _diff(value, prev)})

    # 日次データは今日の行が無ければ最新日を見せる（エクスポートは手動なので当日分が無いことが多い）
    latest_health = DailyHealth.objects.filter(user=user, date__lte=today).first()
    health_row = daily_rows(user, latest_health.date, latest_health.date)[0] if latest_health else None
    return {
        "latest_body": latest_body,
        "latest_is_today": bool(latest_body and latest_body.date == today),
        "previous_body": previous_body,
        "metrics": metrics,
        "metric": {m["name"]: m for m in metrics},
        "weight_change": metrics[0]["change"],
        "health": health_row,
        "health_date": latest_health.date if latest_health else None,
        "health_is_today": bool(latest_health and latest_health.date == today),
    }


def recent_trend(user, today: date, days: int = 7) -> dict:
    """直近 days 日と、その前の同じ日数を比べる。"""
    start = today - timedelta(days=days - 1)
    prev_start = start - timedelta(days=days)
    all_rows = daily_rows(user, prev_start, today)
    prev, rows = all_rows[:days], all_rows[days:]

    def avg_pair(key):
        a, b = _avg([r[key] for r in rows]), _avg([r[key] for r in prev])
        return {"avg": a, "change": _diff(a, b), "spark": [r[key] for r in rows]}

    _, w_last, w_change = _first_last([r["weight"] for r in rows])
    _, f_last, f_change = _first_last([r["body_fat"] for r in rows])
    ex_total = _sum([r["exercise_min"] for r in rows])
    ex_prev = _sum([r["exercise_min"] for r in prev])
    return {
        "days": days,
        "rows": rows,
        "weight": {"last": w_last, "change": w_change, "spark": [r["weight"] for r in rows]},
        "body_fat": {"last": f_last, "change": f_change, "spark": [r["body_fat"] for r in rows]},
        "steps": avg_pair("steps"),
        "exercise": {"total": ex_total, "change": _diff(ex_total, ex_prev), "spark": [r["exercise_min"] for r in rows],
                     "active_days": sum(1 for r in rows if (r["exercise_min"] or 0) >= 1)},
        "sleep": avg_pair("sleep"),
        "resting_hr": avg_pair("resting_hr"),
        "recorded_days": sum(1 for r in rows if r["weight"] is not None),
    }


# --------------------------------------------------------------------------- #
# PC向けに使う：期間の推移・週/月の比較・ワークアウト一覧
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
    """グラフ用の配列。記録の無い日は None（0 と誤読させない）。"""
    weights = [r["weight"] for r in rows]
    moving = []
    for i in range(len(rows)):
        window = [w for w in weights[max(0, i - 6): i + 1] if w is not None]
        moving.append(round(mean(window), 2) if window else None)

    def other_sleep(r):
        # 合計はあるのに内訳（コア・深い・REM）が無い日の分。内訳の合計との差を「内訳なし」として積む
        if r["sleep"] is None:
            return None
        parts = sum(v or 0 for v in (r["sleep_core"], r["sleep_deep"], r["sleep_rem"]))
        rest = round(r["sleep"] - parts, 2)
        return rest if rest > 0.05 else 0

    return {
        "labels": [f"{r['date'].month}/{r['date'].day}" for r in rows],
        "dates": [r["date"].isoformat() for r in rows],
        "weight": weights,
        "weight_ma7": moving,
        "body_fat": [r["body_fat"] for r in rows],
        "exercise_min": [r["exercise_min"] for r in rows],
        "steps": [r["steps"] for r in rows],
        "sleep": [r["sleep"] for r in rows],
        "sleep_parts": [
            {"key": "core", "label": "コア", "slot": 1, "values": [r["sleep_core"] for r in rows]},
            {"key": "deep", "label": "深い", "slot": 2, "values": [r["sleep_deep"] for r in rows]},
            {"key": "rem", "label": "REM", "slot": 3, "values": [r["sleep_rem"] for r in rows]},
            {"key": "other", "label": "内訳なし", "slot": 0, "values": [other_sleep(r) for r in rows]},
        ],
        "sleep_goal": SLEEP_GOAL_HOURS,
    }


def period_summary(rows: list[dict]) -> dict:
    w_first, w_last, w_change = _first_last([r["weight"] for r in rows])
    f_first, f_last, f_change = _first_last([r["body_fat"] for r in rows])
    m_first, m_last, m_change = _first_last([r["muscle"] for r in rows])
    weeks = len(rows) / 7
    ex_total = _sum([r["exercise_min"] for r in rows]) or 0
    sleeps = [r["sleep"] for r in rows if r["sleep"] is not None]
    return {
        "weight": {"first": w_first, "last": w_last, "change": w_change},
        "body_fat": {"first": f_first, "last": f_last, "change": f_change},
        "muscle": {"first": m_first, "last": m_last, "change": m_change},
        "steps_avg": _avg([r["steps"] for r in rows]),
        "exercise_total": ex_total,
        "exercise_per_week": ex_total / weeks if weeks else 0,
        "workout_count": sum(r["workout_count"] for r in rows),
        "workout_km": sum(r["workout_km"] for r in rows),
        "sleep_avg": mean(sleeps) if sleeps else None,
        "sleep_short_nights": sum(1 for s in sleeps if s < 6),
        "resting_hr_avg": _avg([r["resting_hr"] for r in rows]),
        "recorded_days": sum(1 for r in rows if r["weight"] is not None),
        "health_days": sum(1 for r in rows if r["has_health"]),
        "days": len(rows),
    }


def _group_key(day: date, by: str):
    if by == "week":
        return day - timedelta(days=day.weekday())  # 月曜はじまり
    return day.replace(day=1)


def _days_in_month(first: date) -> int:
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return (nxt - first).days


def comparison_table(rows: list[dict], by: str) -> list[dict]:
    """週ごと（by="week"）または月ごと（by="month"）の集計。新しい順。

    「前と比べて」の列は、1つ前の週/月との差（平均の項目は平均の差、合計の項目は合計の差）。
    """
    groups: dict[date, list[dict]] = defaultdict(list)
    for r in rows:
        groups[_group_key(r["date"], by)].append(r)

    out, previous = [], None
    for key in sorted(groups):
        g = groups[key]
        first, last = g[0]["date"], g[-1]["date"]
        item = {
            "key": key,
            "label": f"{key:%m/%d}週" if by == "week" else f"{key.year}年{key.month}月",
            "range": f"{first.month}/{first.day}〜{last.month}/{last.day}",
            "days": len(g),
            "partial": len(g) < (7 if by == "week" else _days_in_month(key)),
            "weight_avg": _avg([r["weight"] for r in g]),
            "fat_avg": _avg([r["body_fat"] for r in g]),
            "muscle_avg": _avg([r["muscle"] for r in g]),
            "steps_avg": _avg([r["steps"] for r in g]),
            "exercise_total": _sum([r["exercise_min"] for r in g]),
            "workout_count": sum(r["workout_count"] for r in g),
            "workout_km": sum(r["workout_km"] for r in g),
            "sleep_avg": _avg([r["sleep"] for r in g]),
            "resting_hr_avg": _avg([r["resting_hr"] for r in g]),
        }
        for k in ("weight_avg", "fat_avg", "steps_avg", "exercise_total", "sleep_avg", "resting_hr_avg"):
            item[k.rsplit("_", 1)[0] + "_diff"] = _diff(item[k], previous[k]) if previous else None
        out.append(item)
        previous = item
    return list(reversed(out))


def workout_list(user, start: date, end: date, limit: int = WORKOUT_LIST_LIMIT) -> dict:
    """期間内のワークアウト（新しい順）。消費エネルギーは kcal に換算して渡す。"""
    lo, hi = _day_bounds(start, end)
    qs = Workout.objects.filter(user=user, start__gte=lo, start__lt=hi)
    items = [
        {
            "start": w.start,
            "kind": w.kind,
            "duration_s": w.duration_s,
            "distance_km": _f(w.distance_km),
            "avg_hr": _f(w.avg_hr),
            "active_kcal": _kcal(w.active_energy_kj),
        }
        for w in qs.order_by("-start")[:limit]
    ]
    return {"items": items, "total": qs.count(), "limit": limit}
