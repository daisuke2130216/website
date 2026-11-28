"""ビュー（表示専用）。

アプリは記録の入力・編集をしない。正本はアプリの外のファイルで、
取り込み画面（PCのみ）か managementコマンドで取り込んだ内容を表示するだけ。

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
from .importers import body_md
from .models import BodyComposition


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
        "sleep_goal": services.SLEEP_GOAL_HOURS,
    }
    return render_for_device(request, "body/dashboard.html", context)


@require_http_methods(["GET", "POST"])
def import_body(request: HttpRequest) -> HttpResponse:
    """体組成ログ.md のアップロード取り込み（PC用画面）。

    スマホ用テンプレートは「PCで開いてください」と案内するだけ（要件：スマホには不要）。
    取り込み処理そのものは body/importers/body_md.py（managementコマンドと共通）。
    """
    result, error = None, None
    if request.method == "POST":
        upload = request.FILES.get("file")
        dry_run = request.POST.get("dry_run") == "1"
        if not upload:
            error = "ファイルを選んでください。"
        elif upload.size > body_md.MAX_BYTES:
            error = "ファイルが大きすぎます（上限 2MB）。"
        else:
            try:
                result = body_md.import_bytes(request.user, upload.read(), dry_run=dry_run)
            except body_md.ImportFileError as e:
                error = str(e)
            else:
                if not dry_run:
                    messages.success(request, result.summary())
        if error:
            messages.error(request, error)

    records = BodyComposition.objects.filter(user=request.user)
    context = {
        "result": result,
        "filename": request.FILES["file"].name if result and "file" in request.FILES else None,
        "columns": body_md.COLUMNS,
        "record_count": records.count(),
        "first_record": records.order_by("date").first(),
        "last_record": records.first(),
    }
    return render_for_device(request, "body/import.html", context)
