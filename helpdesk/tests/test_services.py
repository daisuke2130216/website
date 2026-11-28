from datetime import timedelta

from django.test import TestCase

from helpdesk import services
from helpdesk.models import SLA_TARGET_HOURS, Channel, Priority, Status, Ticket

from .factories import NOW, make_ticket, setup_refs

H = timedelta(hours=1)
D = timedelta(days=1)


class PeriodTests(TestCase):
    def test_period_covers_whole_local_days_including_today(self):
        p = services.Period.ending_now(7, NOW)
        self.assertEqual(p.end.isoformat(), "2026-11-26T00:00:00+09:00")
        self.assertEqual(p.start.isoformat(), "2026-11-19T00:00:00+09:00")
        self.assertEqual(p.previous.end, p.start)
        self.assertEqual(p.label, "2026/11/19 〜 2026/11/25")


class AggregationTests(TestCase):
    def setUp(self):
        self.team, self.other, self.cat, self.agent = setup_refs()
        self.period = services.Period.ending_now(7, NOW)
        p3 = SLA_TARGET_HOURS[Priority.P3]
        # Inside the period: 2 met, 1 breached, 1 open (overdue).
        make_ticket(self.team, self.cat, created=NOW - 2 * D, resolved=NOW - 2 * D + 2 * H, agent=self.agent, satisfaction=5)
        make_ticket(self.team, self.cat, created=NOW - 3 * D, resolved=NOW - 3 * D + 4 * H, agent=self.agent, satisfaction=4)
        make_ticket(self.other, self.cat, created=NOW - 6 * D, resolved=NOW - 6 * D + (p3 + 10) * H, satisfaction=2)
        make_ticket(self.team, self.cat, created=NOW - 5 * D, channel=Channel.PHONE, priority=Priority.P1)
        # Previous period: 1 met.
        make_ticket(self.team, self.cat, created=NOW - 10 * D, resolved=NOW - 10 * D + H, satisfaction=3)
        self.qs = Ticket.objects.all()

    def test_kpis(self):
        k = services.kpis(self.qs, self.period)
        self.assertEqual(k["created"]["value"], 4)
        self.assertEqual(k["created"]["previous"], 1)
        self.assertEqual(k["resolved"]["value"], 3)
        self.assertAlmostEqual(k["sla"]["value"], 200 / 3)
        self.assertEqual(k["sla"]["previous"], 100.0)
        self.assertEqual(k["sla"]["tone"], "bad")  # SLA fell
        self.assertEqual(k["backlog"]["value"], 1)
        self.assertEqual(k["resolution"]["value"], 4.0)  # median of 2h, 4h, 82h
        self.assertAlmostEqual(k["csat"]["value"], 11 / 3)
        self.assertEqual(k["created"]["tone"], "neutral")  # volume has no good direction
        self.assertEqual(len(k["sla"]["spark"]), 12)

    def test_tiny_delta_is_reported_as_no_change(self):
        k = services.kpis(self.qs, self.period)
        self.assertEqual(k["first_response"]["delta"], 0.0)
        self.assertEqual(k["first_response"]["tone"], "neutral")

    def test_backlog_at_counts_tickets_open_at_that_moment(self):
        # At NOW-3d+1h: the NOW-3d ticket (resolved +4h) and the breached one
        # (resolved NOW-6d+82h) are still open, plus the overdue one.
        self.assertEqual(services.backlog_at(self.qs, NOW - 3 * D + H), 3)
        # At NOW-2.5d both of those are resolved; only the overdue one remains,
        # and the NOW-2d ticket does not exist yet.
        self.assertEqual(services.backlog_at(self.qs, NOW - 2.5 * D), 1)

    def test_team_filter(self):
        k = services.kpis(services.base_queryset("infrastructure"), self.period)
        self.assertEqual(k["created"]["value"], 1)
        self.assertEqual(k["sla"]["value"], 0.0)

    def test_volume_trend_daily_fills_gaps(self):
        tr = services.volume_trend(self.qs, self.period)
        self.assertEqual(tr["granularity"], "day")
        self.assertEqual(len(tr["labels"]), 7)
        self.assertEqual(sum(tr["created"]), 4)
        self.assertEqual(sum(tr["resolved"]), 3)

    def test_volume_trend_weekly_for_long_periods(self):
        tr = services.volume_trend(self.qs, services.Period.ending_now(90, NOW))
        self.assertEqual(tr["granularity"], "week")
        self.assertEqual(sum(tr["created"]), 5)
        self.assertTrue(all(label.endswith("週") for label in tr["labels"]))

    def test_breakdowns(self):
        pr = {p["code"]: p["count"] for p in services.backlog_by_priority(self.qs)}
        self.assertEqual(pr, {"P1": 1, "P2": 0, "P3": 0, "P4": 0})
        ch = {c["value"]: c["count"] for c in services.channel_mix(self.qs, self.period)}
        self.assertEqual(ch[Channel.PHONE], 1)
        aging = services.backlog_aging(self.qs, NOW)
        self.assertEqual([a["count"] for a in aging], [0, 0, 1, 0, 0])
        cats = services.by_category(self.qs, self.period)
        self.assertEqual(cats[0]["count"], 4)
        self.assertAlmostEqual(cats[0]["sla"], 200 / 3)

    def test_team_sla_levels(self):
        teams = {t["slug"]: t for t in services.team_sla(self.qs, self.period)}
        self.assertEqual(teams["service-desk"]["rate"], 100.0)
        self.assertEqual(teams["service-desk"]["level"], "good")
        self.assertEqual(teams["infrastructure"]["level"], "critical")

    def test_heatmap_uses_local_weekday_and_hour(self):
        hm = services.arrival_heatmap(self.qs, self.period)
        # NOW-2d = Monday 12:00 JST -> row 0, column 12.
        self.assertEqual(hm["grid"][0][12], 1)
        self.assertEqual(sum(map(sum, hm["grid"])), 4)

    def test_agent_performance(self):
        rows = services.agent_performance(self.qs, self.period)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["resolved"], 2)
        self.assertEqual(rows[0]["median_hours"], 3.0)
        self.assertEqual(rows[0]["sla"], 100.0)

    def test_attention_needed(self):
        flagged = services.attention_needed(self.qs, NOW)
        self.assertEqual([t.status for t in flagged], [Status.IN_PROGRESS])

    def test_empty_database(self):
        Ticket.objects.all().delete()
        data = services.dashboard_data(Ticket.objects.all(), self.period, NOW)
        self.assertIsNone(data["kpis"]["sla"]["value"])
        self.assertEqual(data["kpis"]["sla"]["tone"], "neutral")
        self.assertEqual(data["heatmap"]["max"], 0)
