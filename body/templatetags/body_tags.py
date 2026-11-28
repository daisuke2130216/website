from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from body.importers.health_export import kj_to_kcal

register = template.Library()

DASH = "—"
WEEKDAYS = "月火水木金土日"


@register.filter
def num(value, digits=1):
    if value is None or value == "":
        return DASH
    try:
        return f"{float(value):,.{int(digits)}f}"
    except (TypeError, ValueError):
        return DASH


@register.filter
def signed(value, digits=1):
    """+0.3 / −0.8 / ±0（表示桁で丸めて0なら ±0）。"""
    if value is None:
        return DASH
    digits = int(digits)
    rounded = round(float(value), digits)
    if rounded == 0:
        return "±0"
    text = f"{abs(rounded):,.{digits}f}"
    return f"+{text}" if rounded > 0 else f"−{text}"


@register.filter
def tone(value, better="down"):
    """変化の良し悪し → good / bad / neutral（CSS クラス用）。better は "up" か "down"。"""
    if value is None or round(float(value), 1) == 0:
        return "neutral"
    return "good" if (float(value) > 0) == (better == "up") else "bad"


@register.filter
def minutes(value):
    """75 → 1時間15分"""
    if value is None:
        return DASH
    value = int(round(float(value)))
    h, m = divmod(value, 60)
    if h and m:
        return f"{h}時間{m}分"
    return f"{h}時間" if h else f"{m}分"


@register.filter
def jdate(day, fmt="md"):
    """11/28(土)。fmt="full" で 2026年11月28日(土)。"""
    if not day:
        return DASH
    w = WEEKDAYS[day.weekday()]
    if fmt == "full":
        return f"{day.year}年{day.month}月{day.day}日({w})"
    return f"{day.month}/{day.day}({w})"


@register.filter
def metric(value, digits=1):
    """体組成の値。整数項目（基礎代謝など）は桁区切り。"""
    return num(value, digits)


@register.filter
def kcal(kj):
    """kJ（保存値）→ kcal（表示、小数1桁）。換算は kJ ÷ 4.184。"""
    value = kj_to_kcal(kj)
    return DASH if value is None else f"{value:,.1f}"


@register.filter
def hms(seconds):
    """767 → 12:47、3725 → 1:02:05（ワークアウトの時間）。"""
    if seconds is None:
        return DASH
    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


@register.filter
def hours_hm(hours):
    """7.25 → 7時間15分（睡眠）。"""
    if hours is None:
        return DASH
    total = round(float(hours) * 60)
    h, m = divmod(total, 60)
    return f"{h}時間{m:02d}分"


@register.filter
def get(mapping, key):
    try:
        return mapping[key]
    except (KeyError, IndexError, TypeError):
        return None


@register.simple_tag
def sparkline(values, width=120, height=36, kind="line"):
    """直近の傾向を描く小さな SVG。サーバーで作るのでスマホでも JS 不要。

    kind="line"：記録の無い日は線を途切れさせる（0 と誤読させない）
    kind="bar" ：運動時間など合計値向け
    """
    n = len(values)
    present = [v for v in values if v is not None]
    if not present or n < 2:
        return ""
    pad = 4
    lo, hi = (0, max(present)) if kind == "bar" else (min(present), max(present))
    span = (hi - lo) or 1

    def x(i):
        return pad + (width - 2 * pad) * i / (n - 1)

    def y(v):
        return height - pad - (height - 2 * pad) * (v - lo) / span

    if kind == "bar":
        bw = max(3, (width - 2 * pad) / n - 4)
        bars = "".join(
            f'<rect x="{pad + i * (width - 2 * pad) / n + 2:.1f}" y="{y(v):.1f}" width="{bw:.1f}" '
            f'height="{max(height - pad - y(v), 1 if v else 0):.1f}" rx="2" class="spark-bar"/>'
            for i, v in enumerate(values) if v is not None
        )
        return mark_safe(f'<svg class="spark" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">{bars}</svg>')

    segments, cur = [], []
    for i, v in enumerate(values):
        if v is None:
            if cur:
                segments.append(cur)
            cur = []
        else:
            cur.append(f"{x(i):.1f},{y(v):.1f}")
    if cur:
        segments.append(cur)
    path = " ".join("M" + " L".join(s) for s in segments)
    last_i = max(i for i, v in enumerate(values) if v is not None)
    return format_html(
        '<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" aria-hidden="true">'
        '<path d="{p}" class="spark-line"/><circle cx="{cx}" cy="{cy}" r="3.5" class="spark-dot"/></svg>',
        w=width, h=height, p=path, cx=f"{x(last_i):.1f}", cy=f"{y(values[last_i]):.1f}",
    )


ICONS = {
    "home": '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20h14V9.5"/>',
    "plus": '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
    "chart": '<path d="M4 20V4M4 20h16"/><path d="m7 15 4-5 3 3 5-7"/>',
    "monitor": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "phone": '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18.5h2"/>',
    "logout": '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3"/><path d="M10 16l-4-4 4-4M6 12h10"/>',
    "chev-left": '<path d="m15 18-6-6 6-6"/>',
    "chev-right": '<path d="m9 18 6-6-6-6"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    "up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "down": '<path d="M12 5v14M6 13l6 6 6-6"/>',
    "flat": '<path d="M5 12h14"/>',
    "check": '<path d="m5 12 5 5 9-10"/>',
    "upload": '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>',
    "file": '<path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"/><path d="M14 3v5h5"/>',
    "alert": '<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17v.01"/>',
}


@register.simple_tag
def icon(name, size=20, cls=""):
    return mark_safe(
        f'<svg class="icon {cls}" viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS.get(name, "")}</svg>'
    )


@register.simple_tag
def trend_icon(value, size=14):
    if value is None or round(float(value), 1) == 0:
        return icon("flat", size)
    return icon("up" if value > 0 else "down", size)
