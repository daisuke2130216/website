"""Generate a realistic, reproducible year of service-desk data.

    python manage.py seed_demo            # replace demo data (default seed)
    python manage.py seed_demo --seed 7   # a different but repeatable dataset
    python manage.py seed_demo --days 120

The generator models a few things real desks show, so the dashboard has
something to say:

* weekday/hour arrival profile with a Monday spike and quiet weekends
* effort drawn from a log-normal per priority, scaled per team, and spent
  only during business hours (P1 excepted) so weekends build a backlog
* a slow improvement in resolution speed across the year
* a network outage two weeks ago that floods the desk for one morning
* satisfaction that depends on whether the SLA was met
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from helpdesk.models import (
    SLA_TARGET_HOURS,
    Agent,
    Category,
    Channel,
    Priority,
    Status,
    Team,
    Ticket,
    TicketEvent,
)

TEAMS = [
    # slug, name, speed factor (<1 faster), agents
    ("service-desk", "サービスデスク", 0.85, ["佐藤 美咲", "鈴木 健太", "高橋 里奈", "田中 翔", "伊藤 由佳"]),
    ("infrastructure", "インフラ", 1.0, ["渡辺 大輔", "山本 彩", "中村 拓海", "小林 真央"]),
    ("applications", "業務アプリ", 1.25, ["加藤 直樹", "吉田 葵", "山田 隼人", "佐々木 結衣"]),
    ("security", "セキュリティ", 0.75, ["山口 蓮", "松本 菜々子", "井上 悠"]),
]

# slug, name, team slug, weight, title templates
CATEGORIES = [
    ("account", "アカウント・権限", "service-desk", 22, [
        "{sys}のパスワードをリセットしたい",
        "{sys}にログインできない",
        "{sys}の閲覧権限を追加してほしい",
        "退職者アカウントの停止依頼（{dept}）",
        "共有フォルダのアクセス権申請（{dept}）",
    ]),
    ("device", "PC・周辺機器", "service-desk", 18, [
        "ノートPCの動作が極端に遅い",
        "外部モニターが映らない",
        "キーボードの一部キーが反応しない",
        "新入社員用PCのセットアップ（{dept}）",
        "PCのバッテリーが膨張している",
    ]),
    ("network", "ネットワーク", "infrastructure", 12, [
        "{place}でWi-Fiにつながらない",
        "VPN接続が頻繁に切断される",
        "{place}の有線LANがリンクアップしない",
        "社外から{sys}にアクセスできない",
    ]),
    ("collab", "メール・コラボレーション", "service-desk", 14, [
        "Teams会議で音声が途切れる",
        "メールが送信トレイに残ったまま送れない",
        "共有メールボックスを追加したい",
        "予定表の共有設定を変更したい",
    ]),
    ("business-app", "業務システム", "applications", 16, [
        "{sys}で帳票出力がエラーになる",
        "{sys}の画面表示が崩れる",
        "{sys}のマスタ登録を依頼したい",
        "{sys}の月次バッチが終了しない",
    ]),
    ("software", "ソフトウェア導入", "service-desk", 9, [
        "{app}をインストールしたい",
        "{app}のライセンスが期限切れと表示される",
        "{app}のバージョンアップ依頼",
    ]),
    ("security", "セキュリティ", "security", 5, [
        "不審なメールを受信した",
        "ウイルス対策ソフトが警告を出している",
        "USBメモリの利用申請",
        "フィッシングサイトにID入力してしまった可能性",
    ]),
    ("printer", "プリンター・複合機", "infrastructure", 4, [
        "{place}の複合機で印刷できない",
        "スキャンしたPDFがメールで届かない",
        "トナー交換後もエラー表示が消えない",
    ]),
]

SYSTEMS = ["勤怠システム", "経費精算", "販売管理", "生産管理", "人事システム", "ワークフロー", "SFA", "会計システム"]
APPS = ["Adobe Acrobat", "AutoCAD", "Visual Studio Code", "Tableau", "Zoom", "Python"]
DEPTS = ["営業部", "経理部", "人事部", "製造部", "開発部", "総務部", "品質保証部"]
PLACES = ["本社3F", "本社5F", "大阪支店", "名古屋工場", "会議室A", "第2倉庫"]
REQUESTERS = [
    "青木 修", "石川 さくら", "上田 陽介", "岡田 恵", "木村 誠", "清水 優子", "斎藤 亮", "坂本 千尋",
    "杉山 剛", "高木 麻衣", "竹内 浩二", "中島 結", "西村 和也", "長谷川 茜", "林 慎吾", "藤田 舞",
    "前田 光", "松田 玲奈", "村上 智", "森 早紀", "安田 涼", "横山 綾", "和田 雄一", "近藤 瞳",
]
COMMENTS = [
    "事象を確認しました。ログを取得して調査します。",
    "リモート接続で状況を確認させてください。",
    "再現手順を共有いただけますか。",
    "ベンダーに問い合わせ中です。回答待ちです。",
    "暫定対応を実施しました。経過を確認してください。",
    "設定を変更しました。再起動後に再度お試しください。",
]
RESOLUTIONS = [
    "設定変更により解消しました。",
    "機器を交換して解消しました。",
    "手順書を案内し、ご本人の操作で解決しました。",
    "権限を付与しました。",
    "原因を特定し、恒久対策を実施しました。",
]

PRIORITY_WEIGHTS = {Priority.P1: 4, Priority.P2: 14, Priority.P3: 52, Priority.P4: 30}
CHANNEL_WEIGHTS = {Channel.PORTAL: 46, Channel.EMAIL: 24, Channel.CHAT: 18, Channel.PHONE: 12}
# Relative arrivals per local hour on a weekday (index = hour).
HOUR_PROFILE = [0.1, 0.05, 0.05, 0.05, 0.05, 0.1, 0.3, 0.8, 2.4, 3.6, 3.2, 2.6, 1.2, 2.8, 3.0, 2.6, 2.2, 1.8, 1.0, 0.6, 0.4, 0.3, 0.2, 0.1]
WEEKDAY_VOLUME = [27, 21, 20, 19, 18, 3, 2]  # Mon..Sun mean tickets per day
# Median hands-on effort per priority (P1: wall-clock hours, others: business hours).
WORK_MEDIAN_HOURS = {Priority.P1: 1.3, Priority.P2: 3.5, Priority.P3: 8.0, Priority.P4: 14.0}
BUSINESS_START, BUSINESS_END = 9, 18


def add_business_hours(start: datetime, hours: float) -> datetime:
    """Advance ``start`` by ``hours`` of weekday 09:00-18:00 local time."""
    current = timezone.localtime(start)
    remaining = timedelta(hours=hours)
    while True:
        day_start = current.replace(hour=BUSINESS_START, minute=0, second=0, microsecond=0)
        day_end = current.replace(hour=BUSINESS_END, minute=0, second=0, microsecond=0)
        if current.weekday() >= 5 or current >= day_end:
            current = (day_start + timedelta(days=1))
            continue
        if current < day_start:
            current = day_start
        available = day_end - current
        if remaining <= available:
            return current + remaining
        remaining -= available
        current = day_start + timedelta(days=1)


@dataclass
class Draft:
    ticket: Ticket
    events: list[TicketEvent]


class Command(BaseCommand):
    help = "デモ用のサービスデスクデータ（チケット・対応履歴）を生成します。既存のデモデータは置き換えます。"

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=int, default=20261128, help="乱数シード（同じ値なら同じデータ）")
        parser.add_argument("--days", type=int, default=365, help="生成する日数（今日を含む過去日数）")

    @transaction.atomic
    def handle(self, *args, seed: int, days: int, **options):
        rng = random.Random(seed)
        now = timezone.now()

        TicketEvent.objects.all().delete()
        Ticket.objects.all().delete()
        Agent.objects.all().delete()
        Category.objects.all().delete()
        Team.objects.all().delete()

        teams, agents, speed = {}, {}, {}
        for slug, name, factor, names in TEAMS:
            team = Team.objects.create(slug=slug, name=name)
            teams[slug] = team
            speed[slug] = factor
            agents[slug] = [Agent.objects.create(name=n, team=team) for n in names]

        categories = []
        for slug, name, team_slug, weight, templates in CATEGORIES:
            cat = Category.objects.create(slug=slug, name=name)
            categories.append((cat, teams[team_slug], weight, templates))

        drafts: list[Draft] = []
        today = timezone.localtime(now).date()
        outage_day = today - timedelta(days=14)

        for offset in range(days - 1, -1, -1):
            day = today - timedelta(days=offset)
            # Gentle growth in demand across the year (+15%).
            growth = 1 + 0.15 * (1 - offset / max(days, 1))
            mean = WEEKDAY_VOLUME[day.weekday()] * growth
            n = self._poisson(rng, mean)
            for _ in range(n):
                hour = rng.choices(range(24), weights=HOUR_PROFILE)[0]
                created = self._at(day, hour, rng.randrange(60), rng.randrange(60))
                if created > now:
                    continue
                drafts.append(self._draft(rng, created, now, categories, agents, speed, progress=1 - offset / days))

            if day == outage_day:
                # Core switch failure: a burst of network tickets 09:00-11:00.
                net = next(c for c in categories if c[0].slug == "network")
                for _ in range(38):
                    created = self._at(day, 9, rng.randrange(120), rng.randrange(60))
                    drafts.append(
                        self._draft(rng, created, now, [net], agents, speed, progress=1 - offset / days, outage=True)
                    )

        drafts.sort(key=lambda d: d.ticket.created_at)
        for i, d in enumerate(drafts, start=1):
            d.ticket.number = f"INC-{i:06d}"
        Ticket.objects.bulk_create([d.ticket for d in drafts], batch_size=500)

        events = []
        for d in drafts:
            for e in d.events:
                e.ticket = d.ticket
                events.append(e)
        TicketEvent.objects.bulk_create(events, batch_size=1000)

        open_count = sum(1 for d in drafts if d.ticket.resolved_at is None)
        self.stdout.write(
            self.style.SUCCESS(
                f"チケット {len(drafts):,} 件（未解決 {open_count:,} 件）・対応履歴 {len(events):,} 件を生成しました。"
            )
        )

    # ------------------------------------------------------------------ #

    @staticmethod
    def _poisson(rng: random.Random, lam: float) -> int:
        # Knuth; lam is small (< 40) so this is fast and exact enough.
        limit, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= rng.random()
            if p <= limit:
                return k
            k += 1

    @staticmethod
    def _at(day, hour, minute, second) -> datetime:
        minute_total = hour * 60 + minute
        h, m = divmod(min(minute_total, 23 * 60 + 59), 60)
        return timezone.make_aware(datetime.combine(day, time(h, m, second)))

    def _draft(self, rng, created, now, categories, agents, speed, progress, outage=False) -> Draft:
        cat, team, _, templates = rng.choices(categories, weights=[c[2] for c in categories])[0]
        priority = Priority.P2 if outage and rng.random() < 0.7 else rng.choices(
            list(PRIORITY_WEIGHTS), weights=list(PRIORITY_WEIGHTS.values())
        )[0]
        if cat.slug == "security" and priority > Priority.P2 and rng.random() < 0.5:
            priority = Priority.P2
        channel = Channel.PHONE if outage and rng.random() < 0.5 else rng.choices(
            list(CHANNEL_WEIGHTS), weights=list(CHANNEL_WEIGHTS.values())
        )[0]
        title = rng.choice(templates).format(
            sys=rng.choice(SYSTEMS), app=rng.choice(APPS), dept=rng.choice(DEPTS), place=rng.choice(PLACES)
        )
        if outage:
            title = f"【障害】{rng.choice(PLACES)}でネットワークに接続できない"
        requester = rng.choice(REQUESTERS)
        agent = rng.choice(agents[team.slug])
        target = SLA_TARGET_HOURS[priority]

        # Effort is a log-normal around a per-priority median, faster for some
        # teams and improving ~20% across the year. P1 is worked around the
        # clock; everything else only moves during business hours, which is
        # what makes Friday-evening tickets breach and the backlog swell over
        # weekends - the same shape a real desk shows.
        improvement = 1.12 - 0.25 * progress
        load = 2.0 if outage else 1.0
        median = WORK_MEDIAN_HOURS[priority] * speed[team.slug] * improvement * load
        work = rng.lognormvariate(math.log(median), 0.75)
        if priority >= Priority.P3 and rng.random() < 0.08:
            work *= rng.uniform(3, 12)  # the long tail: waits on vendors, parts, approvals
        work = max(work, 0.15)

        clock = (lambda start, h: start + timedelta(hours=h)) if priority == Priority.P1 else add_business_hours
        first_response = clock(created, min(work * rng.uniform(0.05, 0.25), 2.0) + rng.uniform(0.05, 0.4))
        resolved = clock(created, work)
        sla_due = created + timedelta(hours=target)

        ticket = Ticket(
            title=title,
            description=f"{requester}さん（{rng.choice(DEPTS)}）からの問い合わせ。\n{title}。業務に影響が出ているため対応をお願いします。",
            requester=requester,
            category=cat,
            team=team,
            assignee=agent,
            priority=priority,
            channel=channel,
            created_at=created,
            sla_due_at=sla_due,
        )
        events = [TicketEvent(kind=TicketEvent.Kind.CREATED, actor=requester, message=f"{Channel(channel).label}で受付", created_at=created)]

        if first_response <= now:
            ticket.first_response_at = first_response
            events.append(TicketEvent(kind=TicketEvent.Kind.ASSIGNED, actor="サービスデスク", message=f"{agent.name} に割り当て", created_at=first_response - timedelta(minutes=1)))
            events.append(TicketEvent(kind=TicketEvent.Kind.STATUS, actor=agent.name, message="新規 → 対応中", created_at=first_response))
            mid = first_response + (resolved - first_response) / 2
            if resolved - first_response > timedelta(hours=2) and mid <= now:
                events.append(TicketEvent(kind=TicketEvent.Kind.COMMENT, actor=agent.name, message=rng.choice(COMMENTS), created_at=mid))
        else:
            if rng.random() < 0.6:
                ticket.assignee = None

        if resolved <= now:
            ticket.resolved_at = resolved
            ticket.status = Status.CLOSED if now - resolved > timedelta(days=3) else Status.RESOLVED
            events.append(TicketEvent(kind=TicketEvent.Kind.STATUS, actor=agent.name, message=f"対応中 → 解決済　{rng.choice(RESOLUTIONS)}", created_at=resolved))
            if ticket.status == Status.CLOSED:
                events.append(TicketEvent(kind=TicketEvent.Kind.STATUS, actor="システム", message="解決済 → 完了（自動クローズ）", created_at=resolved + timedelta(days=3)))
            if rng.random() < 0.62:
                met = resolved <= sla_due
                weights = [1, 2, 8, 34, 55] if met else [8, 18, 34, 28, 12]
                ticket.satisfaction = rng.choices([1, 2, 3, 4, 5], weights=weights)[0]
        elif ticket.first_response_at is None:
            ticket.status = Status.NEW
        else:
            ticket.status = Status.PENDING if rng.random() < 0.22 else Status.IN_PROGRESS
            if ticket.status == Status.PENDING:
                events.append(TicketEvent(kind=TicketEvent.Kind.STATUS, actor=agent.name, message="対応中 → 保留（依頼者の回答待ち）", created_at=min(now, first_response + timedelta(hours=1))))

        return Draft(ticket=ticket, events=events)
