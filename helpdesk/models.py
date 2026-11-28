"""Domain model for an IT service desk.

A ticket belongs to one category and is routed to one team; it may be assigned
to an agent of that team. SLA deadlines are derived from priority when the
ticket is first saved, so every aggregation can compare ``resolved_at`` with a
stored ``sla_due_at`` instead of recomputing targets in SQL.
"""

from datetime import timedelta

from django.db import models
from django.urls import reverse
from django.utils import timezone


class Team(models.Model):
    name = models.CharField("チーム名", max_length=64, unique=True)
    slug = models.SlugField(unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = verbose_name_plural = "チーム"

    def __str__(self) -> str:
        return self.name


class Agent(models.Model):
    name = models.CharField("氏名", max_length=64)
    team = models.ForeignKey(Team, on_delete=models.PROTECT, related_name="agents", verbose_name="チーム")
    is_active = models.BooleanField("在籍中", default=True)

    class Meta:
        ordering = ["team__name", "name"]
        verbose_name = verbose_name_plural = "担当者"

    def __str__(self) -> str:
        return self.name


class Category(models.Model):
    name = models.CharField("カテゴリ名", max_length=64, unique=True)
    slug = models.SlugField(unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = verbose_name_plural = "カテゴリ"

    def __str__(self) -> str:
        return self.name


class Priority(models.IntegerChoices):
    P1 = 1, "P1 緊急"
    P2 = 2, "P2 高"
    P3 = 3, "P3 中"
    P4 = 4, "P4 低"


# Resolution targets per priority, in calendar hours from creation. Kept in
# code, not the DB, because they are a policy decision that should be reviewed
# together with the code that measures them.
SLA_TARGET_HOURS: dict[int, int] = {
    Priority.P1: 4,
    Priority.P2: 24,
    Priority.P3: 72,
    Priority.P4: 120,
}


class Status(models.TextChoices):
    NEW = "new", "新規"
    IN_PROGRESS = "in_progress", "対応中"
    PENDING = "pending", "保留"
    RESOLVED = "resolved", "解決済"
    CLOSED = "closed", "完了"


OPEN_STATUSES = (Status.NEW, Status.IN_PROGRESS, Status.PENDING)
DONE_STATUSES = (Status.RESOLVED, Status.CLOSED)


class Channel(models.TextChoices):
    PORTAL = "portal", "ポータル"
    EMAIL = "email", "メール"
    PHONE = "phone", "電話"
    CHAT = "chat", "チャット"


class TicketQuerySet(models.QuerySet):
    def open(self):
        return self.filter(status__in=OPEN_STATUSES)

    def done(self):
        return self.filter(status__in=DONE_STATUSES, resolved_at__isnull=False)


class Ticket(models.Model):
    number = models.CharField("チケット番号", max_length=16, unique=True, editable=False)
    title = models.CharField("件名", max_length=200)
    description = models.TextField("内容", blank=True)
    requester = models.CharField("依頼者", max_length=64)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="tickets", verbose_name="カテゴリ")
    team = models.ForeignKey(Team, on_delete=models.PROTECT, related_name="tickets", verbose_name="担当チーム")
    assignee = models.ForeignKey(
        Agent, on_delete=models.SET_NULL, null=True, blank=True, related_name="tickets", verbose_name="担当者"
    )
    priority = models.PositiveSmallIntegerField("優先度", choices=Priority.choices, default=Priority.P3)
    status = models.CharField("ステータス", max_length=16, choices=Status.choices, default=Status.NEW)
    channel = models.CharField("受付チャネル", max_length=16, choices=Channel.choices, default=Channel.PORTAL)
    created_at = models.DateTimeField("起票日時", default=timezone.now, db_index=True)
    first_response_at = models.DateTimeField("初回応答日時", null=True, blank=True)
    resolved_at = models.DateTimeField("解決日時", null=True, blank=True, db_index=True)
    sla_due_at = models.DateTimeField("SLA期限", editable=False)
    satisfaction = models.PositiveSmallIntegerField(
        "満足度", null=True, blank=True, choices=[(i, f"{i}") for i in range(1, 6)]
    )

    objects = TicketQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = verbose_name_plural = "チケット"
        indexes = [models.Index(fields=["status", "priority"])]

    def __str__(self) -> str:
        return f"{self.number} {self.title}"

    def save(self, *args, **kwargs):
        if not self.sla_due_at or self._priority_changed():
            self.sla_due_at = self.created_at + timedelta(hours=SLA_TARGET_HOURS[self.priority])
        if not self.number:
            # Number is assigned after the first insert so it follows the PK.
            super().save(*args, **kwargs)
            self.number = f"INC-{self.pk:06d}"
            kwargs = {k: v for k, v in kwargs.items() if k != "force_insert"}
            kwargs["update_fields"] = ["number"]
        super().save(*args, **kwargs)

    def _priority_changed(self) -> bool:
        if not self.pk:
            return False
        old = Ticket.objects.filter(pk=self.pk).values_list("priority", flat=True).first()
        return old is not None and old != self.priority

    def get_absolute_url(self) -> str:
        return reverse("helpdesk:ticket_detail", args=[self.number])

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES

    @property
    def resolution_hours(self) -> float | None:
        if not self.resolved_at:
            return None
        return (self.resolved_at - self.created_at).total_seconds() / 3600

    @property
    def sla_met(self) -> bool | None:
        """True/False once resolved; None while still open."""
        if not self.resolved_at:
            return None
        return self.resolved_at <= self.sla_due_at

    def sla_state(self, now=None) -> str:
        """One of: met, breached, overdue, at_risk, on_track."""
        if self.resolved_at:
            return "met" if self.sla_met else "breached"
        now = now or timezone.now()
        if now > self.sla_due_at:
            return "overdue"
        total = (self.sla_due_at - self.created_at).total_seconds()
        remaining = (self.sla_due_at - now).total_seconds()
        return "at_risk" if total and remaining / total < 0.25 else "on_track"


class TicketEvent(models.Model):
    class Kind(models.TextChoices):
        CREATED = "created", "起票"
        ASSIGNED = "assigned", "割当"
        STATUS = "status", "ステータス変更"
        COMMENT = "comment", "コメント"

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField("種別", max_length=16, choices=Kind.choices)
    actor = models.CharField("実施者", max_length=64)
    message = models.TextField("内容", blank=True)
    created_at = models.DateTimeField("日時", default=timezone.now)

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = verbose_name_plural = "対応履歴"

    def __str__(self) -> str:
        return f"{self.ticket.number} {self.get_kind_display()}"
