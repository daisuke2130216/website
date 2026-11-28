"""ビュー。

どのビューも「端末に関係なく同じ context を作り、render_for_device() で描画する」。
PC用かスマホ用かの判断はビューには書かない（body/device.py に集約）。

ログイン必須は settings の LoginRequiredMiddleware が全ビューにかけているので、
ここで @login_required を付ける必要はない。
"""

from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.views import LoginView
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import services
from .device import DeviceTemplateMixin, render_for_device
from .forms import DailyForm, ExerciseForm
from .models import BodyComposition, Exercise, Sleep

MINUTE_PRESETS = (10, 20, 30, 45, 60, 90)
SLEEP_PRESETS = ("5.5", "6", "6.5", "7", "7.5", "8")


class DeviceLoginView(DeviceTemplateMixin, LoginView):
    """Django 標準のログイン画面。テンプレートだけ端末別にする。"""

    template_name = "registration/login.html"
    redirect_authenticated_user = True


@require_GET
def dashboard(request: HttpRequest) -> HttpResponse:
    today = timezone.localdate()
    period = services.parse_period(request.GET, today)
    rows = services.daily_rows(request.user, period["start"], period["end"])

    # スマホ用テンプレートは snapshot / trend を、PC用は period 以降を主に使う。
    # 要件どおり「同じビュー・同じデータ」を両方に渡し、何を見せるかはテンプレートが決める。
    context = {
        "today": today,
        "snapshot": services.today_snapshot(request.user, today),
        "trend": services.recent_trend(request.user, today),
        "period": period,
        "presets": services.PERIOD_PRESETS,
        "summary": services.period_summary(rows),
        "chart": services.chart_series(rows),
        "weekly": services.comparison_table(rows, "week"),
        "monthly": services.comparison_table(rows, "month"),
        "sleep_goal": services.SLEEP_GOAL_HOURS,
    }
    return render_for_device(request, "body/dashboard.html", context)


def _parse_day(value: str | None) -> date:
    today = timezone.localdate()
    if value is None:
        return today
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise Http404("日付の形式が正しくありません")
    if day > today:
        raise Http404("未来の日付は記録できません")
    return day


def _record_url(day: date) -> str:
    if day == timezone.localdate():
        return reverse("body:record")
    return reverse("body:record_day", args=[day.isoformat()])


@require_http_methods(["GET", "POST"])
def record(request: HttpRequest, day: str | None = None) -> HttpResponse:
    """その日の記録を入力する画面。

    1画面に2つのフォーム（1日1件の項目／運動の追加）があり、
    POST の action で区別する。保存後はリダイレクト（再読込で二重登録しない）。
    """
    the_day = _parse_day(day)
    today = timezone.localdate()
    daily_form = DailyForm(user=request.user, day=the_day)
    exercise_form = ExerciseForm(initial={"kind": Exercise.Kind.WALK})

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "daily":
            daily_form = DailyForm(request.POST, user=request.user, day=the_day)
            if daily_form.is_valid():
                saved = daily_form.save()
                messages.success(request, f"{the_day.month}/{the_day.day} の{'・'.join(saved)}を保存しました。")
                return redirect(_record_url(the_day))
        elif action == "exercise":
            exercise_form = ExerciseForm(request.POST)
            if exercise_form.is_valid():
                ex = exercise_form.save(commit=False)
                ex.user, ex.date = request.user, the_day
                ex.save()
                messages.success(request, f"{ex.get_kind_display()} {ex.minutes}分を追加しました。")
                return redirect(_record_url(the_day))

    last_body = BodyComposition.objects.filter(user=request.user, date__lt=the_day).first()
    context = {
        "day": the_day,
        "weekday": services.WEEKDAYS[the_day.weekday()],
        "is_today": the_day == today,
        "prev_day": the_day - timedelta(days=1),
        "next_day": the_day + timedelta(days=1) if the_day < today else None,
        "daily_form": daily_form,
        "exercise_form": exercise_form,
        "exercises": Exercise.objects.filter(user=request.user, date=the_day).order_by("created_at"),
        "has_body": daily_form.body is not None,
        "has_sleep": daily_form.sleep is not None,
        "last_body": last_body,
        "minute_presets": MINUTE_PRESETS,
        "sleep_presets": SLEEP_PRESETS,
        "recent": services.recent_days(request.user, today),
    }
    return render_for_device(request, "body/record.html", context)


@require_POST
def delete_daily(request: HttpRequest, day: str, kind: str) -> HttpResponse:
    the_day = _parse_day(day)
    model = {"body": BodyComposition, "sleep": Sleep}.get(kind)
    if model is None:
        raise Http404
    deleted, _ = model.objects.filter(user=request.user, date=the_day).delete()
    if deleted:
        messages.info(request, f"{the_day.month}/{the_day.day} の{model._meta.verbose_name}を削除しました。")
    return redirect(_record_url(the_day))


@require_POST
def delete_exercise(request: HttpRequest, pk: int) -> HttpResponse:
    # user で絞るので、他人の記録の id を指定しても 404 になる
    ex = get_object_or_404(Exercise, pk=pk, user=request.user)
    ex.delete()
    messages.info(request, f"{ex.get_kind_display()} {ex.minutes}分を削除しました。")
    return redirect(_record_url(ex.date))
