from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from helpdesk.models import Priority, Ticket

from .factories import make_ticket, setup_refs


class ViewTests(TestCase):
    def setUp(self):
        self.team, self.other, self.cat, self.agent = setup_refs()
        now = timezone.now()
        self.done = make_ticket(self.team, self.cat, created=now - timedelta(days=1), resolved=now - timedelta(hours=20), title="プリンターが動かない", agent=self.agent)
        self.overdue = make_ticket(self.other, self.cat, created=now - timedelta(days=10), priority=Priority.P1, title="VPN障害")

    def test_dashboard_renders(self):
        res = self.client.get(reverse("helpdesk:dashboard"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "SLA達成率")
        self.assertContains(res, 'id="chart-data"')
        self.assertContains(res, self.overdue.number)  # in the attention list

    def test_dashboard_ignores_bad_params(self):
        res = self.client.get(reverse("helpdesk:dashboard"), {"days": "abc", "team": "nope"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context["days"], 30)
        self.assertIsNone(res.context["team"])

    def test_dashboard_team_filter(self):
        res = self.client.get(reverse("helpdesk:dashboard"), {"days": 7, "team": "service-desk"})
        self.assertEqual(res.context["team"], self.team)
        self.assertNotContains(res, self.overdue.number)

    def test_api_summary(self):
        res = self.client.get(reverse("helpdesk:api_summary"), {"days": 90})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["period"]["days"], 90)
        self.assertEqual(body["kpis"]["created"]["value"], 2)

    def test_ticket_list_filters_and_sorts(self):
        url = reverse("helpdesk:ticket_list")
        self.assertContains(self.client.get(url), self.done.number)
        res = self.client.get(url, {"status": "open"})
        self.assertNotContains(res, self.done.number)
        self.assertContains(res, self.overdue.number)
        res = self.client.get(url, {"q": "プリンター"})
        self.assertEqual(list(res.context["page"]), [self.done])
        res = self.client.get(url, {"sla": "overdue"})
        self.assertEqual(list(res.context["page"]), [self.overdue])
        res = self.client.get(url, {"sort": "priority"})
        self.assertEqual(res.context["page"][0], self.overdue)

    def test_ticket_list_tolerates_invalid_filter(self):
        res = self.client.get(reverse("helpdesk:ticket_list"), {"priority": "9", "page": "999"})
        self.assertEqual(res.status_code, 200)

    def test_ticket_detail(self):
        res = self.client.get(self.done.get_absolute_url())
        self.assertContains(res, self.done.title)
        self.assertEqual(self.client.get(reverse("helpdesk:ticket_detail", args=["INC-999999"])).status_code, 404)

    def test_csv_export_respects_filters_and_has_bom(self):
        res = self.client.get(reverse("helpdesk:ticket_export"), {"status": "open"})
        body = b"".join(res.streaming_content).decode("utf-8")
        self.assertTrue(body.startswith("﻿チケット番号"))
        self.assertIn(self.overdue.number, body)
        self.assertNotIn(self.done.number, body)

    def test_post_not_allowed(self):
        self.assertEqual(self.client.post(reverse("helpdesk:dashboard")).status_code, 405)


class SeedCommandTests(TestCase):
    def test_seed_is_reproducible_and_dashboard_renders(self):
        call_command("seed_demo", days=21, seed=3, stdout=open("/dev/null", "w"))
        first = list(Ticket.objects.order_by("number").values_list("title", "priority")[:20])
        self.assertGreater(Ticket.objects.count(), 100)
        self.assertTrue(Ticket.objects.filter(resolved_at__isnull=True).exists())
        self.assertFalse(Ticket.objects.filter(resolved_at__gt=timezone.now()).exists())

        call_command("seed_demo", days=21, seed=3, stdout=open("/dev/null", "w"))
        self.assertEqual(first, list(Ticket.objects.order_by("number").values_list("title", "priority")[:20]))

        for days in (7, 30, 90, 180):
            self.assertEqual(self.client.get(reverse("helpdesk:dashboard"), {"days": days}).status_code, 200)
