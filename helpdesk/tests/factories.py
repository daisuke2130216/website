"""Tiny helpers for building tickets in tests without a factory library."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from helpdesk.models import Agent, Category, Status, Team, Ticket

JST = ZoneInfo("Asia/Tokyo")
# A fixed Wednesday noon so period boundaries are predictable.
NOW = datetime(2026, 11, 25, 12, 0, tzinfo=JST)


def setup_refs():
    team = Team.objects.create(name="サービスデスク", slug="service-desk")
    other = Team.objects.create(name="インフラ", slug="infrastructure")
    cat = Category.objects.create(name="アカウント", slug="account")
    agent = Agent.objects.create(name="佐藤", team=team)
    return team, other, cat, agent


def make_ticket(team, category, *, created, resolved=None, priority=3, agent=None, satisfaction=None, status=None, **kw):
    if status is None:
        status = Status.RESOLVED if resolved else Status.IN_PROGRESS
    t = Ticket(
        title=kw.pop("title", "テスト"),
        requester=kw.pop("requester", "依頼者"),
        team=team,
        category=category,
        assignee=agent,
        priority=priority,
        status=status,
        created_at=created,
        first_response_at=kw.pop("first_response_at", created + timedelta(minutes=30)),
        resolved_at=resolved,
        satisfaction=satisfaction,
        **kw,
    )
    t.save()
    return t
