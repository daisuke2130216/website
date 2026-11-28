from datetime import timedelta

from django.test import TestCase

from helpdesk.models import SLA_TARGET_HOURS, Priority, Ticket

from .factories import NOW, make_ticket, setup_refs


class TicketModelTests(TestCase):
    def setUp(self):
        self.team, _, self.cat, self.agent = setup_refs()

    def test_number_and_sla_due_are_assigned_on_create(self):
        t = make_ticket(self.team, self.cat, created=NOW, priority=Priority.P2)
        self.assertEqual(t.number, f"INC-{t.pk:06d}")
        self.assertEqual(t.sla_due_at, NOW + timedelta(hours=SLA_TARGET_HOURS[Priority.P2]))
        self.assertEqual(Ticket.objects.get(pk=t.pk).number, t.number)

    def test_changing_priority_recomputes_sla_due(self):
        t = make_ticket(self.team, self.cat, created=NOW, priority=Priority.P4)
        t.priority = Priority.P1
        t.save()
        t.refresh_from_db()
        self.assertEqual(t.sla_due_at, NOW + timedelta(hours=SLA_TARGET_HOURS[Priority.P1]))

    def test_unrelated_update_keeps_sla_due(self):
        t = make_ticket(self.team, self.cat, created=NOW, priority=Priority.P3)
        due = t.sla_due_at
        t.title = "変更"
        t.save()
        t.refresh_from_db()
        self.assertEqual(t.sla_due_at, due)

    def test_sla_state(self):
        p1 = SLA_TARGET_HOURS[Priority.P1]
        met = make_ticket(self.team, self.cat, created=NOW, priority=Priority.P1, resolved=NOW + timedelta(hours=1))
        breached = make_ticket(self.team, self.cat, created=NOW, priority=Priority.P1, resolved=NOW + timedelta(hours=p1 + 1))
        open_t = make_ticket(self.team, self.cat, created=NOW, priority=Priority.P1)

        self.assertEqual(met.sla_state(), "met")
        self.assertTrue(met.sla_met)
        self.assertEqual(breached.sla_state(), "breached")
        self.assertEqual(open_t.sla_state(NOW + timedelta(hours=1)), "on_track")
        self.assertEqual(open_t.sla_state(NOW + timedelta(hours=p1 * 0.8)), "at_risk")
        self.assertEqual(open_t.sla_state(NOW + timedelta(hours=p1 + 0.1)), "overdue")
        self.assertIsNone(open_t.sla_met)

    def test_resolution_hours(self):
        t = make_ticket(self.team, self.cat, created=NOW, resolved=NOW + timedelta(hours=5, minutes=30))
        self.assertAlmostEqual(t.resolution_hours, 5.5)
