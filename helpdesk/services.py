"""Aggregations behind the dashboard.

Every function takes the ticket queryset to aggregate (already narrowed by the
team filter) and a :class:`Period`. Nothing here reads the request, so the same
numbers feed the HTML page, the JSON API and the tests.

Definitions (kept in one place so the UI and the docs agree):

* 起票数        tickets created inside the period
* 解決数        tickets whose ``resolved_at`` falls inside the period
* バックログ    open tickets at the end of the period
* SLA達成率     share of tickets resolved in the period that met ``sla_due_at``
* 解決時間      median hours from creation to resolution (resolved in period)
* 初回応答      median hours from creation to first response (created in period)
* 満足度        mean satisfaction score (1-5) of tickets resolved in the period
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.db.models import Count, F, Q, QuerySet
from django.db.models.functions import ExtractHour, ExtractWeekDay, TruncDate
from django.utils import timezone

from .models import OPEN_STATUSES, Agent, Channel, Priority, Status, Team, Ticket

PERIOD_CHOICES = (7, 30, 90, 180)
DEFAULT_PERIOD = 30
SLA_TARGET_RATE = 90.0  # percent; the line the team SLA meters are judged against
AGING_BUCKETS = (
    ("1日未満", 0, 1),
    ("1〜3日", 1, 3),
    ("3〜7日", 3, 7),
    ("7〜14日", 7, 14),
    ("14日以上", 14, None),
)
WEEKDAYS_JA = ("月", "火", "水", "木", "金", "土", "日")


@dataclass(frozen=True)
class Period:
    days: int
    end: datetime  # exclusive

    @classmethod
    def ending_now(cls, days: int, now: datetime | None = None) -> Period:
        """Whole local days, ending with (and including) today."""
        now = timezone.localtime(now or timezone.now())
        end = timezone.make_aware(datetime.combine(now.date() + timedelta(days=1), time.min))
        return cls(days=days, end=end)

    @property
    def start(self) -> datetime:
        return self.end - timedelta(days=self.days)

    @property
    def previous(self) -> Period:
        return Period(days=self.days, end=self.start)

    @property
    def label(self) -> str:
        last = timezone.localtime(self.end - timedelta(seconds=1)).date()
        first = timezone.localtime(self.start).date()
        return f"{first:%Y/%m/%d} 〜 {last:%Y/%m/%d}"


# --------------------------------------------------------------------------- #
# Primitive measures
# --------------------------------------------------------------------------- #


def _created(qs: QuerySet, start: datetime, end: datetime) -> QuerySet:
    return qs.filter(created_at__gte=start, created_at__lt=end)


def _resolved(qs: QuerySet, start: datetime, end: datetime) -> QuerySet:
    return qs.filter(resolved_at__gte=start, resolved_at__lt=end)


def backlog_at(qs: QuerySet, moment: datetime) -> int:
    """Tickets that existed and were still unresolved at ``moment``."""
    return (
        qs.filter(created_at__lt=moment)
        .filter(Q(resolved_at__isnull=True) | Q(resolved_at__gte=moment))
        .count()
    )


def sla_rate(qs: QuerySet) -> float | None:
    """Percent of resolved tickets in ``qs`` that met their SLA, or None if empty."""
    agg = qs.filter(resolved_at__isnull=False).aggregate(
        total=Count("pk"), met=Count("pk", filter=Q(resolved_at__lte=F("sla_due_at")))
    )
    if not agg["total"]:
        return None
    return agg["met"] * 100 / agg["total"]


def median_resolution_hours(qs: QuerySet) -> float | None:
    rows = qs.filter(resolved_at__isnull=False).values_list("created_at", "resolved_at")
    hours = [(r - c).total_seconds() / 3600 for c, r in rows]
    return statistics.median(hours) if hours else None


def median_first_response_hours(qs: QuerySet) -> float | None:
    rows = qs.filter(first_response_at__isnull=False).values_list("created_at", "first_response_at")
    hours = [(r - c).total_seconds() / 3600 for c, r in rows]
    return statistics.median(hours) if hours else None


def mean_satisfaction(qs: QuerySet) -> float | None:
    scores = list(qs.filter(satisfaction__isnull=False).values_list("satisfaction", flat=True))
    return sum(scores) / len(scores) if scores else None


# --------------------------------------------------------------------------- #
# KPI tiles
# --------------------------------------------------------------------------- #


def _delta(current, previous):
    if current is None or previous is None:
        return None
    return current - previous


def _sub_periods(period: Period, n: int = 12) -> list[tuple[datetime, datetime]]:
    step = (period.end - period.start) / n
    return [(period.start + step * i, period.start + step * (i + 1)) for i in range(n)]


def kpis(qs: QuerySet, period: Period) -> dict:
    """Headline metrics with the change against the previous equal-length period.

    ``better`` says which direction is good for the reader ("up", "down" or
    None for neutral volume metrics); the template colours deltas from it.
    """
    prev = period.previous
    created_now = _created(qs, period.start, period.end)
    created_prev = _created(qs, prev.start, prev.end)
    resolved_now = _resolved(qs, period.start, period.end)
    resolved_prev = _resolved(qs, prev.start, prev.end)

    slices = _sub_periods(period)

    def spark(fn):
        return [fn(a, b) for a, b in slices]

    tiles = {
        "sla": {
            "label": "SLA達成率",
            "value": sla_rate(resolved_now),
            "previous": sla_rate(resolved_prev),
            "unit": "%",
            "better": "up",
            "target": SLA_TARGET_RATE,
            "spark": spark(lambda a, b: sla_rate(_resolved(qs, a, b))),
        },
        "created": {
            "label": "起票数",
            "value": created_now.count(),
            "previous": created_prev.count(),
            "unit": "件",
            "better": None,
            "spark": spark(lambda a, b: _created(qs, a, b).count()),
        },
        "resolved": {
            "label": "解決数",
            "value": resolved_now.count(),
            "previous": resolved_prev.count(),
            "unit": "件",
            "better": "up",
            "spark": spark(lambda a, b: _resolved(qs, a, b).count()),
        },
        "backlog": {
            "label": "未解決バックログ",
            "value": backlog_at(qs, period.end),
            "previous": backlog_at(qs, prev.end),
            "unit": "件",
            "better": "down",
            "spark": spark(lambda a, b: backlog_at(qs, b)),
        },
        "resolution": {
            "label": "解決時間（中央値）",
            "value": median_resolution_hours(resolved_now),
            "previous": median_resolution_hours(resolved_prev),
            "unit": "時間",
            "better": "down",
            "spark": spark(lambda a, b: median_resolution_hours(_resolved(qs, a, b))),
        },
        "first_response": {
            "label": "初回応答（中央値）",
            "value": median_first_response_hours(created_now),
            "previous": median_first_response_hours(created_prev),
            "unit": "時間",
            "better": "down",
            "spark": spark(lambda a, b: median_first_response_hours(_created(qs, a, b))),
        },
        "csat": {
            "label": "満足度",
            "value": mean_satisfaction(resolved_now),
            "previous": mean_satisfaction(resolved_prev),
            "unit": "/ 5",
            "better": "up",
            "spark": spark(lambda a, b: mean_satisfaction(_resolved(qs, a, b))),
        },
    }
    # Precision each unit is displayed at; a change that rounds to zero is "no change".
    display_step = {"%": 0.05, "件": 0.5, "時間": 0.05, "/ 5": 0.005}
    for tile in tiles.values():
        tile["delta"] = _delta(tile["value"], tile["previous"])
        d, better = tile["delta"], tile["better"]
        if d is not None and abs(d) < display_step[tile["unit"]]:
            tile["delta"] = d = 0.0
        if d is None or d == 0 or better is None:
            tile["tone"] = "neutral"
        else:
            tile["tone"] = "good" if (d > 0) == (better == "up") else "bad"
    return tiles


# --------------------------------------------------------------------------- #
# Charts
# --------------------------------------------------------------------------- #


def _local_date(dt: datetime) -> date:
    return timezone.localtime(dt).date()


def volume_trend(qs: QuerySet, period: Period) -> dict:
    """Created vs resolved per day (<= 31 days) or per ISO week (longer periods)."""
    first_day = _local_date(period.start)
    last_day = _local_date(period.end - timedelta(seconds=1))
    weekly = period.days > 31

    def counts(field: str) -> dict[date, int]:
        rows = (
            qs.filter(**{f"{field}__gte": period.start, f"{field}__lt": period.end})
            .annotate(d=TruncDate(field))
            .values("d")
            .annotate(n=Count("pk"))
        )
        return {r["d"]: r["n"] for r in rows}

    created, resolved = counts("created_at"), counts("resolved_at")

    def bucket(d: date) -> date:
        return d - timedelta(days=d.weekday()) if weekly else d

    keys: list[date] = []
    day = first_day
    while day <= last_day:
        k = bucket(day)
        if not keys or keys[-1] != k:
            keys.append(k)
        day += timedelta(days=1)

    c_series = dict.fromkeys(keys, 0)
    r_series = dict.fromkeys(keys, 0)
    for d, n in created.items():
        c_series[bucket(d)] = c_series.get(bucket(d), 0) + n
    for d, n in resolved.items():
        r_series[bucket(d)] = r_series.get(bucket(d), 0) + n

    fmt = "%m/%d"
    return {
        "granularity": "week" if weekly else "day",
        "labels": [(f"{k:{fmt}}週" if weekly else f"{k:{fmt}}") for k in keys],
        "dates": [k.isoformat() for k in keys],
        "created": [c_series[k] for k in keys],
        "resolved": [r_series[k] for k in keys],
    }


def by_category(qs: QuerySet, period: Period) -> list[dict]:
    """Created volume per category, with that category's SLA rate, largest first."""
    created = _created(qs, period.start, period.end)
    resolved = _resolved(qs, period.start, period.end)
    sla = {
        r["category__name"]: (r["met"] * 100 / r["total"] if r["total"] else None)
        for r in resolved.values("category__name").annotate(
            total=Count("pk"), met=Count("pk", filter=Q(resolved_at__lte=F("sla_due_at")))
        )
    }
    rows = created.values("category__name", "category__slug").annotate(n=Count("pk")).order_by("-n", "category__name")
    total = sum(r["n"] for r in rows) or 1
    return [
        {
            "name": r["category__name"],
            "slug": r["category__slug"],
            "count": r["n"],
            "share": r["n"] * 100 / total,
            "sla": sla.get(r["category__name"]),
        }
        for r in rows
    ]


def backlog_by_priority(qs: QuerySet) -> list[dict]:
    open_qs = qs.filter(status__in=OPEN_STATUSES)
    counts = dict(open_qs.values_list("priority").annotate(n=Count("pk")))
    total = sum(counts.values())
    return [
        {
            "value": p.value,
            "code": f"P{p.value}",
            "label": p.label,
            "count": counts.get(p.value, 0),
            "share": (counts.get(p.value, 0) * 100 / total) if total else 0,
        }
        for p in Priority
    ]


def backlog_by_status(qs: QuerySet) -> list[dict]:
    counts = dict(qs.filter(status__in=OPEN_STATUSES).values_list("status").annotate(n=Count("pk")))
    return [{"value": s.value, "label": s.label, "count": counts.get(s.value, 0)} for s in Status if s in OPEN_STATUSES]


def backlog_aging(qs: QuerySet, now: datetime | None = None) -> list[dict]:
    now = now or timezone.now()
    ages = [
        (now - c).total_seconds() / 86400 for c in qs.filter(status__in=OPEN_STATUSES).values_list("created_at", flat=True)
    ]
    out = []
    for label, lo, hi in AGING_BUCKETS:
        n = sum(1 for a in ages if a >= lo and (hi is None or a < hi))
        out.append({"label": label, "count": n})
    return out


def channel_mix(qs: QuerySet, period: Period) -> list[dict]:
    counts = dict(_created(qs, period.start, period.end).values_list("channel").annotate(n=Count("pk")))
    total = sum(counts.values())
    return [
        {
            "value": c.value,
            "label": c.label,
            "count": counts.get(c.value, 0),
            "share": (counts.get(c.value, 0) * 100 / total) if total else 0,
        }
        for c in Channel
    ]


def team_sla(qs: QuerySet, period: Period) -> list[dict]:
    resolved = _resolved(qs, period.start, period.end)
    rows = {
        r["team_id"]: r
        for r in resolved.values("team_id").annotate(
            total=Count("pk"), met=Count("pk", filter=Q(resolved_at__lte=F("sla_due_at")))
        )
    }
    team_ids = set(qs.values_list("team_id", flat=True).distinct())
    out = []
    for team in Team.objects.filter(pk__in=team_ids):
        r = rows.get(team.pk, {"total": 0, "met": 0})
        rate = r["met"] * 100 / r["total"] if r["total"] else None
        if rate is None:
            level = "none"
        elif rate >= SLA_TARGET_RATE:
            level = "good"
        elif rate >= SLA_TARGET_RATE - 10:
            level = "warning"
        else:
            level = "critical"
        out.append({"name": team.name, "slug": team.slug, "rate": rate, "total": r["total"], "met": r["met"], "level": level})
    return sorted(out, key=lambda t: (t["rate"] is None, -(t["rate"] or 0)))


def arrival_heatmap(qs: QuerySet, period: Period) -> dict:
    """Ticket arrivals by local weekday (Mon..Sun) and hour (0..23)."""
    rows = (
        _created(qs, period.start, period.end)
        .annotate(wd=ExtractWeekDay("created_at"), hr=ExtractHour("created_at"))
        .values("wd", "hr")
        .annotate(n=Count("pk"))
    )
    grid = [[0] * 24 for _ in range(7)]
    for r in rows:
        # Django: 1 = Sunday ... 7 = Saturday  ->  0 = Monday ... 6 = Sunday
        grid[(r["wd"] + 5) % 7][r["hr"]] += r["n"]
    peak = max((max(row) for row in grid), default=0)
    return {"weekdays": list(WEEKDAYS_JA), "grid": grid, "max": peak}


def agent_performance(qs: QuerySet, period: Period) -> list[dict]:
    resolved = _resolved(qs, period.start, period.end).filter(assignee__isnull=False)
    open_counts = dict(qs.filter(status__in=OPEN_STATUSES, assignee__isnull=False).values_list("assignee").annotate(n=Count("pk")))

    per_agent: dict[int, dict] = {}
    for aid, name, team, created, res, due, sat in resolved.values_list(
        "assignee_id", "assignee__name", "assignee__team__name", "created_at", "resolved_at", "sla_due_at", "satisfaction"
    ):
        a = per_agent.setdefault(aid, {"name": name, "team": team, "hours": [], "met": 0, "scores": []})
        a["hours"].append((res - created).total_seconds() / 3600)
        a["met"] += res <= due
        if sat is not None:
            a["scores"].append(sat)

    # Include agents who only hold open work in this window.
    for agent in Agent.objects.filter(pk__in=set(open_counts) - set(per_agent)).select_related("team"):
        per_agent[agent.pk] = {"name": agent.name, "team": agent.team.name, "hours": [], "met": 0, "scores": []}

    out = []
    for aid, a in per_agent.items():
        n = len(a["hours"])
        out.append(
            {
                "name": a["name"],
                "team": a["team"],
                "open": open_counts.get(aid, 0),
                "resolved": n,
                "median_hours": statistics.median(a["hours"]) if n else None,
                "sla": a["met"] * 100 / n if n else None,
                "csat": sum(a["scores"]) / len(a["scores"]) if a["scores"] else None,
            }
        )
    return sorted(out, key=lambda r: (-r["resolved"], r["name"]))


def attention_needed(qs: QuerySet, now: datetime | None = None, limit: int = 8) -> list[Ticket]:
    """Open tickets past or close to their SLA deadline, most urgent first."""
    now = now or timezone.now()
    candidates = (
        qs.filter(status__in=OPEN_STATUSES)
        .select_related("assignee", "team", "category")
        .order_by("sla_due_at")[: limit * 4]
    )
    flagged = [t for t in candidates if t.sla_state(now) in ("overdue", "at_risk")]
    return flagged[:limit]


# --------------------------------------------------------------------------- #
# Composition
# --------------------------------------------------------------------------- #


def dashboard_data(qs: QuerySet, period: Period, now: datetime | None = None) -> dict:
    return {
        "period": {"days": period.days, "start": period.start.isoformat(), "end": period.end.isoformat(), "label": period.label},
        "kpis": kpis(qs, period),
        "trend": volume_trend(qs, period),
        "categories": by_category(qs, period),
        "priority": backlog_by_priority(qs),
        "status": backlog_by_status(qs),
        "aging": backlog_aging(qs, now),
        "channels": channel_mix(qs, period),
        "teams": team_sla(qs, period),
        "heatmap": arrival_heatmap(qs, period),
        "agents": agent_performance(qs, period),
    }


def base_queryset(team_slug: str | None = None) -> QuerySet:
    qs = Ticket.objects.all()
    if team_slug:
        qs = qs.filter(team__slug=team_slug)
    return qs
