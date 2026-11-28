import math

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

DASH = "—"

SLA_STATES = {
    # state: (label, tone, icon)
    "met": ("SLA達成", "good", "check"),
    "breached": ("SLA未達", "critical", "x"),
    "overdue": ("期限超過", "critical", "alert"),
    "at_risk": ("期限間近", "warning", "clock"),
    "on_track": ("期限内", "neutral", "clock"),
}

ICONS = {
    # 16px stroke icons (Lucide-style geometry, drawn inline so nothing loads remotely)
    "check": '<path d="M3.5 8.5l3 3 6-7"/>',
    "x": '<path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/>',
    "alert": '<path d="M8 2.5l6 11H2z"/><path d="M8 7v3M8 12v.01"/>',
    "clock": '<circle cx="8" cy="8" r="5.5"/><path d="M8 5v3l2 1.5"/>',
    "minus": '<path d="M4 8h8"/>',
    "up": '<path d="M8 12.5V3.5M4 7.5l4-4 4 4"/>',
    "down": '<path d="M8 3.5v9M4 8.5l4 4 4-4"/>',
}


@register.simple_tag
def icon(name: str, cls: str = "") -> str:
    body = ICONS.get(name, "")
    return mark_safe(
        f'<svg class="icon {cls}" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" '
        f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{body}</svg>'
    )


@register.filter
def num(value, digits: int = 0) -> str:
    if value is None:
        return DASH
    try:
        return f"{float(value):,.{int(digits)}f}"
    except (TypeError, ValueError):
        return DASH


@register.filter
def duration(hours) -> str:
    """Human duration from hours: 45分 / 7.5時間 / 3.2日."""
    if hours is None:
        return DASH
    hours = float(hours)
    if hours < 1:
        return f"{max(1, round(hours * 60))}分"
    if hours < 48:
        return f"{hours:.1f}時間"
    return f"{hours / 24:.1f}日"


@register.filter
def get(mapping, key):
    try:
        return mapping[key]
    except (KeyError, IndexError, TypeError):
        return None


@register.simple_tag
def delta(tile) -> str:
    """Signed change vs the previous period, in the tile's own unit."""
    d = tile.get("delta")
    if d is None:
        return "前期間データなし"
    unit = tile.get("unit")
    if d == 0:
        return "変化なし"
    if unit == "%":
        text = f"{d:+.1f}pt"
    elif unit == "件":
        text = f"{d:+,.0f}件"
    elif unit == "時間":
        text = f"{d:+.1f}時間"
    else:
        text = f"{d:+.2f}"
    return text


@register.simple_tag
def delta_icon(tile) -> str:
    d = tile.get("delta")
    if d is None or abs(d) < 1e-9:
        return icon("minus")
    return icon("up" if d > 0 else "down")


@register.simple_tag
def sparkline(values, width: int = 112, height: int = 32) -> str:
    """Inline SVG trend line. Gaps (None) break the line instead of faking zeros."""
    points = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(points) < 2:
        return ""
    vals = [v for _, v in points]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    pad = 4
    n = len(values) - 1 or 1

    def xy(i, v):
        x = pad + (width - 2 * pad) * i / n
        y = height - pad - (height - 2 * pad) * (v - lo) / span
        return x, y

    segments, current = [], []
    for i, v in enumerate(values):
        if v is None:
            if current:
                segments.append(current)
            current = []
        else:
            current.append(xy(i, v))
    if current:
        segments.append(current)
    path = " ".join("M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in seg) for seg in segments)
    lx, ly = xy(*points[-1])
    return format_html(
        '<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" aria-hidden="true">'
        '<path d="{p}" class="spark-line"/><circle cx="{x}" cy="{y}" r="3" class="spark-dot"/></svg>',
        w=width, h=height, p=path, x=f"{lx:.1f}", y=f"{ly:.1f}",
    )


@register.filter
def heat_step(value, peak) -> int:
    """Bucket a count into 0..6 for the sequential heatmap ramp (0 = none)."""
    if not value or not peak:
        return 0
    return max(1, min(6, math.ceil(6 * value / peak)))


@register.filter
def sla_label(state):
    return SLA_STATES.get(state, (DASH, "neutral", "minus"))[0]


@register.simple_tag
def sla_badge(state) -> str:
    label, tone, ic = SLA_STATES.get(state, (DASH, "neutral", "minus"))
    return format_html('<span class="badge badge-{}">{}{}</span>', tone, icon(ic), label)


@register.simple_tag
def ticket_sla_badge(ticket, now) -> str:
    return sla_badge(ticket.sla_state(now))


@register.simple_tag(takes_context=True)
def query(context, **changes) -> str:
    """Current query string with some keys replaced (None/'' removes the key)."""
    params = context["request"].GET.copy()
    for k, v in changes.items():
        if v in (None, ""):
            params.pop(k, None)
        else:
            params[k] = v
    encoded = params.urlencode()
    return f"?{encoded}" if encoded else "?"


@register.simple_tag(takes_context=True)
def sort_link(context, key: str, label: str) -> str:
    current = context.get("sort") or "-created"
    if current == key:
        nxt, state = f"-{key}", "ascending"
    elif current == f"-{key}":
        nxt, state = key, "descending"
    else:
        nxt, state = f"-{key}", None
    href = query(context, sort=nxt, page=None)
    arrow = {"ascending": "▲", "descending": "▼"}.get(state, "")
    return format_html(
        '<a class="sort-link{}" href="{}">{}<span class="sort-arrow" aria-hidden="true">{}</span></a>',
        " is-active" if state else "", href, label, arrow,
    )


@register.filter
def priority_class(value) -> str:
    return f"prio prio-{value}"


@register.filter
def split_words(value: str) -> list[str]:
    return value.split()


@register.filter
def subtract(a, b):
    try:
        return a - b
    except TypeError:
        return None


@register.filter
def signed(value) -> str:
    if value is None:
        return DASH
    return f"{value:+,}" if value else "0"


@register.filter
def chart_height(rows: int) -> int:
    """Pixel height for a horizontal bar chart: 34px per row plus the axis band."""
    return 34 * max(int(rows or 0), 1) + 40


@register.filter
def timesince_ja(due, now) -> str:
    """'あと3時間' / '2日超過' relative to ``now``."""
    if not due or not now:
        return DASH
    secs = (due - now).total_seconds()
    hours = abs(secs) / 3600
    if hours < 1:
        text = f"{max(1, round(hours * 60))}分"
    elif hours < 48:
        text = f"{hours:.0f}時間"
    else:
        text = f"{hours / 24:.0f}日"
    return f"あと{text}" if secs >= 0 else f"{text}超過"
