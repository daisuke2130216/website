"""ビュー（表示専用）。

アプリは記録の入力・編集をしない。正本はアプリの外のファイル
（体組成ログ.md、Health Auto Export の CSV）で、取り込み画面（PCのみ）か
managementコマンドで取り込んだ内容を表示するだけ。

どのビューも「端末に関係なく同じ context を作り、render_for_device() で描画する」。
PC用かスマホ用かの判断はビューには書かない（body/device.py に集約）。

ログイン必須は settings の LoginRequiredMiddleware が全ビューにかけているので、
ここで @login_required を付ける必要はない。
"""

from django.contrib import messages
from django.contrib.auth.views import LoginView
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from . import services
from .device import DeviceTemplateMixin, render_for_device
from .importers import body_md, dispatch
from .importers.common import ImportFileError
from .models import BodyComposition, DailyHealth, Workout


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
    # 「同じビュー・同じデータ」を両方に渡し、何を見せるかはテンプレートが決める。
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
        "workouts": services.workout_list(request.user, period["start"], period["end"]),
        "sleep_goal": services.SLEEP_GOAL_HOURS,
    }
    return render_for_device(request, "body/dashboard.html", context)


@require_http_methods(["GET", "POST"])
def import_body(request: HttpRequest) -> HttpResponse:
    """データ取り込み（PC用画面）。体組成ログ.md・Health Auto Export の zip / CSV のどれでも受け付ける。

    ファイルの種類の判別は body/importers/dispatch.py、取り込み処理は
    body/importers/body_md.py と health_export.py（managementコマンドと共通）。
    スマホ用テンプレートは「PCで開いてください」と案内するだけ（要件：スマホには不要）。
    """
    results, notes, errors = [], [], []
    dry_run = request.POST.get("dry_run") == "1"
    if request.method == "POST":
        uploads = request.FILES.getlist("file")
        if not uploads:
            errors.append("ファイルを選んでください。")
        for upload in uploads:
            try:
                file_results, ignored = dispatch.import_upload(request.user, upload.name, upload.read(), dry_run=dry_run)
            except ImportFileError as e:
                errors.append(str(e))
                continue
            results.extend(file_results)
            if ignored:
                notes.append(f"「{upload.name}」の中の対象外のファイル {ignored}件（心拍数の詳細・ルートなど）は無視しました。")
        for e in errors:
            messages.error(request, e)
        if results and not dry_run:
            messages.success(request, f"{len(results)}ファイルを取り込みました。")

    context = {
        "results": results,
        "notes": notes,
        "dry_run": dry_run,
        "columns": body_md.COLUMNS,
        "status": [
            ("体組成", BodyComposition.objects.filter(user=request.user), "date"),
            ("日次データ", DailyHealth.objects.filter(user=request.user), "date"),
            ("ワークアウト", Workout.objects.filter(user=request.user), "start"),
        ],
    }
    context["status"] = [
        {"label": label, "count": qs.count(), "first": qs.order_by(field).values_list(field, flat=True).first(),
         "last": qs.order_by(f"-{field}").values_list(field, flat=True).first()}
        for label, qs, field in context["status"]
    ]
    return render_for_device(request, "body/import.html", context)
