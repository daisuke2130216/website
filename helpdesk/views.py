import csv

from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import services
from .forms import TicketFilterForm
from .models import Team, Ticket

PAGE_SIZE = 25


def _dashboard_params(request: HttpRequest) -> tuple[int, Team | None]:
    try:
        days = int(request.GET.get("days", services.DEFAULT_PERIOD))
    except ValueError:
        days = services.DEFAULT_PERIOD
    if days not in services.PERIOD_CHOICES:
        days = services.DEFAULT_PERIOD
    team = Team.objects.filter(slug=request.GET.get("team") or "").first()
    return days, team


@require_GET
def dashboard(request: HttpRequest) -> HttpResponse:
    days, team = _dashboard_params(request)
    now = timezone.now()
    period = services.Period.ending_now(days, now)
    qs = services.base_queryset(team.slug if team else None)
    data = services.dashboard_data(qs, period, now)

    chart_data = {
        "trend": data["trend"],
        "categories": [{"name": c["name"], "count": c["count"]} for c in data["categories"]],
        "aging": data["aging"],
    }
    context = {
        "data": data,
        "chart_data": chart_data,
        "period": period,
        "days": days,
        "period_choices": services.PERIOD_CHOICES,
        "team": team,
        "teams": Team.objects.all(),
        "attention": services.attention_needed(qs, now),
        "now": now,
        "sla_target": services.SLA_TARGET_RATE,
        "open_total": sum(p["count"] for p in data["priority"]),
        "channel_total": sum(c["count"] for c in data["channels"]),
        "heat_steps": range(1, 7),
        "sla_met": sum(t["met"] for t in data["teams"]),
        "sla_missed": sum(t["total"] - t["met"] for t in data["teams"]),
        "overdue_now": qs.open().filter(sla_due_at__lt=now).count(),
    }
    return render(request, "helpdesk/dashboard.html", context)


@require_GET
def api_summary(request: HttpRequest) -> JsonResponse:
    days, team = _dashboard_params(request)
    period = services.Period.ending_now(days)
    data = services.dashboard_data(services.base_queryset(team.slug if team else None), period)
    data["team"] = team.slug if team else None
    return JsonResponse(data, json_dumps_params={"ensure_ascii": False})


def _filtered(request: HttpRequest):
    form = TicketFilterForm(request.GET or None)
    qs = Ticket.objects.select_related("category", "team", "assignee")
    return form, form.filter(qs) if form.is_bound else qs.order_by("-created_at", "-pk")


@require_GET
def ticket_list(request: HttpRequest) -> HttpResponse:
    form, qs = _filtered(request)
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(
        request,
        "helpdesk/ticket_list.html",
        {
            "form": form,
            "page": page,
            "now": timezone.now(),
            "sort": request.GET.get("sort", "-created"),
            "elided": page.paginator.get_elided_page_range(page.number, on_each_side=2, on_ends=1),
        },
    )


class _Echo:
    def write(self, value):
        return value


@require_GET
def ticket_export(request: HttpRequest) -> StreamingHttpResponse:
    """CSV of the current list filter. UTF-8 with BOM so Excel opens it cleanly."""
    _, qs = _filtered(request)
    writer = csv.writer(_Echo())
    header = ["チケット番号", "件名", "依頼者", "カテゴリ", "チーム", "担当者", "優先度", "ステータス", "受付チャネル", "起票日時", "初回応答日時", "解決日時", "SLA期限", "SLA", "満足度"]

    def fmt(dt):
        return timezone.localtime(dt).strftime("%Y-%m-%d %H:%M") if dt else ""

    def rows():
        yield "﻿" + writer.writerow(header)
        for t in qs.iterator(chunk_size=1000):
            sla = {True: "達成", False: "未達", None: ""}[t.sla_met]
            yield writer.writerow(
                [
                    t.number, t.title, t.requester, t.category.name, t.team.name,
                    t.assignee.name if t.assignee else "", t.get_priority_display(), t.get_status_display(),
                    t.get_channel_display(), fmt(t.created_at), fmt(t.first_response_at), fmt(t.resolved_at),
                    fmt(t.sla_due_at), sla, t.satisfaction or "",
                ]
            )

    filename = f"tickets_{timezone.localtime():%Y%m%d_%H%M}.csv"
    response = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@require_GET
def ticket_detail(request: HttpRequest, number: str) -> HttpResponse:
    ticket = get_object_or_404(Ticket.objects.select_related("category", "team", "assignee"), number=number)
    now = timezone.now()
    elapsed_end = ticket.resolved_at or now
    total = (ticket.sla_due_at - ticket.created_at).total_seconds()
    used = (elapsed_end - ticket.created_at).total_seconds()
    return render(
        request,
        "helpdesk/ticket_detail.html",
        {
            "ticket": ticket,
            "events": ticket.events.all(),
            "now": now,
            "sla_state": ticket.sla_state(now),
            "sla_used_pct": max(0.0, used * 100 / total) if total else 0,
            "elapsed_hours": used / 3600,
            "related": Ticket.objects.filter(requester=ticket.requester).exclude(pk=ticket.pk).select_related("category")[:5],
        },
    )
