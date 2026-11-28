"""PC用 / スマホ用テンプレートの切り替え

方式：「ビューとデータは1つ、テンプレートだけ2系統」

    リクエスト
      │
      ▼
    DeviceMiddleware ……… request.device = "pc" か "mobile" を決める（判定はここ1か所だけ）
      │
      ▼
    ビュー（views.py） …… 端末を気にせず、同じデータ（context）を作る
      │
      ▼
    render_for_device() … request.device を見て
                           templates/pc/<名前> か templates/mobile/<名前> を選ぶ

判定の優先順位（DeviceMiddleware）
  1. URL の ?view=pc / ?view=mobile  … 手動切替。cookie に保存して以後も維持する
     ?view=auto で cookie を消して自動判定に戻す
  2. cookie "device"                 … 1 で保存した手動切替の値
  3. User-Agent                      … ブラウザが送る端末情報の文字列から推定（自動判定）

なぜ CSS のメディアクエリ（画面幅で見た目を変える方式）ではなくサーバー側で分けるのか
  - スマホ用とPC用で「見せる内容」自体が違う（スマホ=今日と直近7日、PC=期間指定のグラフと集計表）。
    CSS だと両方のHTMLを毎回送って片方を隠すことになり、スマホで重いグラフ用JSまで読み込む。
  - テンプレートが分かれていると、片方を直してももう片方が崩れない。
  欠点は User-Agent 判定が推定にすぎないこと。そのため手動切替（?view=）を必ず用意する。

キャッシュの注意
  同じURLでも端末によって返すHTMLが変わるので、レスポンスに
  "Vary: User-Agent, Cookie" を付け、途中のキャッシュがPC用HTMLを
  スマホに返してしまうことを防ぐ。
"""

import re

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.cache import patch_vary_headers

PC = "pc"
MOBILE = "mobile"
DEVICES = (PC, MOBILE)
COOKIE_NAME = "device"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365

# スマホとみなす User-Agent。
# - Android は「Mobile」を含む場合だけスマホ（含まないのはタブレット）
# - iPad はタブレットなので PC 扱い（最近の iPad は Mac と同じ UA を送るため、どのみち PC になる）
MOBILE_UA = re.compile(
    r"iPhone|iPod|Android.+Mobile|Windows Phone|BlackBerry|Opera Mini|IEMobile|Mobile Safari",
    re.IGNORECASE,
)


def detect_from_user_agent(user_agent: str) -> str:
    return MOBILE if MOBILE_UA.search(user_agent or "") else PC


class DeviceMiddleware:
    """全リクエストで request.device（"pc" / "mobile"）を決める。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        requested = request.GET.get("view")
        saved = request.COOKIES.get(COOKIE_NAME)

        if requested in DEVICES:  # 1. URL で手動指定
            request.device = requested
        elif saved in DEVICES and requested != "auto":  # 2. 以前の手動指定
            request.device = saved
        else:  # 3. 自動判定
            request.device = detect_from_user_agent(request.headers.get("User-Agent", ""))
        request.device_is_manual = requested in DEVICES or (saved in DEVICES and requested != "auto")

        response = self.get_response(request)

        if requested in DEVICES:
            response.set_cookie(COOKIE_NAME, requested, max_age=COOKIE_MAX_AGE, samesite="Lax")
        elif requested == "auto":
            response.delete_cookie(COOKIE_NAME)
        patch_vary_headers(response, ("User-Agent", "Cookie"))
        return response


def device_template_names(request: HttpRequest, template_name: str) -> list[str]:
    """候補テンプレートを優先順に返す。

    例：device="mobile", template_name="body/dashboard.html"
        → ["mobile/body/dashboard.html", "body/dashboard.html"]
    端末別が無ければ共通テンプレートを使う（今回は全画面で両方用意している）。
    """
    device = getattr(request, "device", PC)
    return [f"{device}/{template_name}", template_name]


def render_for_device(request: HttpRequest, template_name: str, context: dict | None = None, **kwargs) -> HttpResponse:
    """関数ビュー用：django.shortcuts.render の端末対応版。

    render() はテンプレート名のリストを受け取ると、先頭から順に探して
    最初に見つかったものを使う。候補リストを渡すだけで切替が成立する。
    """
    return render(request, device_template_names(request, template_name), context, **kwargs)


class DeviceTemplateMixin:
    """クラスビュー用：get_template_names() を端末対応にする（ログイン画面で使用）。"""

    def get_template_names(self):
        names = []
        for name in super().get_template_names():
            names.extend(device_template_names(self.request, name))
        return names


def device_context(request: HttpRequest) -> dict:
    """テンプレートで {{ device }} と切替リンクを使えるようにする context processor。"""
    device = getattr(request, "device", PC)
    return {
        "device": device,
        "is_mobile": device == MOBILE,
        "device_is_manual": getattr(request, "device_is_manual", False),
        "other_device": PC if device == MOBILE else MOBILE,
    }
