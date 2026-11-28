from django import forms
from django.db.models import F, Q, QuerySet
from django.utils import timezone

from .models import DONE_STATUSES, OPEN_STATUSES, Category, Priority, Status, Team

STATUS_GROUPS = [
    ("", "すべて"),
    ("open", "未解決（新規・対応中・保留）"),
    ("done", "解決済・完了"),
] + [(s.value, s.label) for s in Status]

SLA_CHOICES = [
    ("", "すべて"),
    ("overdue", "期限超過（未解決）"),
    ("breached", "未達で解決"),
    ("met", "達成"),
]

SORTS = {
    "created": "created_at",
    "-created": "-created_at",
    "due": "sla_due_at",
    "-due": "-sla_due_at",
    "priority": "priority",
    "-priority": "-priority",
    "number": "number",
    "-number": "-number",
}


class TicketFilterForm(forms.Form):
    q = forms.CharField(label="キーワード", required=False, widget=forms.TextInput(attrs={"placeholder": "番号・件名・依頼者", "type": "search"}))
    status = forms.ChoiceField(label="ステータス", choices=STATUS_GROUPS, required=False)
    priority = forms.TypedChoiceField(label="優先度", choices=[("", "すべて")] + list(Priority.choices), coerce=int, required=False, empty_value=None)
    category = forms.ModelChoiceField(label="カテゴリ", queryset=Category.objects.all(), to_field_name="slug", required=False, empty_label="すべて")
    team = forms.ModelChoiceField(label="チーム", queryset=Team.objects.all(), to_field_name="slug", required=False, empty_label="すべて")
    sla = forms.ChoiceField(label="SLA", choices=SLA_CHOICES, required=False)
    sort = forms.ChoiceField(choices=[(k, k) for k in SORTS], required=False, widget=forms.HiddenInput)

    def filter(self, qs: QuerySet) -> QuerySet:
        """Apply the cleaned filters. Invalid values are ignored rather than erroring."""
        data = self.cleaned_data if self.is_valid() else {}
        if q := (data.get("q") or "").strip():
            qs = qs.filter(Q(number__icontains=q) | Q(title__icontains=q) | Q(requester__icontains=q))
        status = data.get("status")
        if status == "open":
            qs = qs.filter(status__in=OPEN_STATUSES)
        elif status == "done":
            qs = qs.filter(status__in=DONE_STATUSES)
        elif status:
            qs = qs.filter(status=status)
        if data.get("priority"):
            qs = qs.filter(priority=data["priority"])
        if data.get("category"):
            qs = qs.filter(category=data["category"])
        if data.get("team"):
            qs = qs.filter(team=data["team"])
        sla = data.get("sla")
        if sla == "overdue":
            qs = qs.filter(status__in=OPEN_STATUSES, sla_due_at__lt=timezone.now())
        elif sla == "breached":
            qs = qs.filter(resolved_at__gt=F("sla_due_at"))
        elif sla == "met":
            qs = qs.filter(resolved_at__lte=F("sla_due_at"))
        return qs.order_by(SORTS.get(data.get("sort") or "", "-created_at"), "-pk")
