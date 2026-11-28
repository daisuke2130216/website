"""Health Auto Export（iPhone アプリ）の CSV 取り込み。

正本は CSV 側。アプリは表示専用で、取り込むたびに CSV の内容で上書きする：
  日次データ   … 日付で上書き       （HealthAutoExport-YYYY-MM-DD-YYYY-MM-DD.csv、1日1行）
  ワークアウト … 種類＋開始日時で上書き（Workouts-YYYYMMDD_HHMMSS-YYYYMMDD_HHMMSS.csv、1回1行）
同じファイルを何度取り込んでも結果は同じ。エクスポートの最終日は途中のデータなので、
次回の取り込みで上書きされる前提。

このモジュールはビュー（/import/）と managementコマンド（import_health_export）の両方から呼ばれる。

    import_zip(user, data)          … エクスポートの zip。対象の2種類の CSV だけを取り込み、他は無視
    import_csv(user, name, data)    … CSV 単体。ファイル名の先頭で種類を判別
    csv_kind(name)                  … "daily" / "workouts" / None（対象外）

読み取りのルール
  - 列は位置ではなく列名で探す（アプリの設定で列の増減・並べ替えが起きるため）
    知らない列は無視、必要な列が無ければ空欄として扱う。名前のない列（行末の空の列）は捨てる
  - 空欄は None。数値でない値はその行を「読み取れなかった行」として飛ばす
  - 小数はフィールドごとの桁に丸める（例：7.22695166233513 → 7.2）
  - 行の全列は元の文字列のまま raw（JSONField）に保存する
  - 日時はタイムゾーンなしで出力されるので、settings.TIME_ZONE（Asia/Tokyo）の時刻として扱う
  - 日次データの日付は「日付/時間」列の日付をそのまま使う（睡眠もずらさない）
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import PurePosixPath

from django.db import transaction
from django.utils import timezone

from body.models import DailyHealth, Workout

from . import common
from .common import ImportFileError, ImportResult, SkippedLine

MAX_CSV_BYTES = 20 * 1024 * 1024
MAX_ZIP_BYTES = 200 * 1024 * 1024
DAILY_PREFIX = "HealthAutoExport-"
WORKOUTS_PREFIX = "Workouts-"
KJ_PER_KCAL = Decimal("4.184")


@dataclass(frozen=True)
class Col:
    """CSV の列とモデルのフィールドの対応。places=None は整数。"""

    field: str
    header: str
    places: int | None


DAILY_DATE_HEADER = "日付/時間"
DAILY_COLUMNS = (
    Col("exercise_min", "Appleエクササイズ時間 (min)", 1),
    Col("active_energy_kj", "アクティブエネルギー (kJ)", 1),
    Col("steps", "ステップカウント (count)", None),
    Col("distance_km", "ウォーキング + ランニング距離 (km)", 2),
    Col("flights", "登ったフライト数 (count)", None),
    Col("stand_hours", "アップルスタンドアワー (count)", None),
    Col("resting_hr", "安静時心拍数 (count/min)", 1),
    Col("hrv_ms", "心拍変動 (ms)", 1),
    Col("walking_hr", "歩行心拍数平均 (count/min)", 1),
    Col("vo2max", "VO2 Max (ml/(kg·min))", 1),
    Col("sleep_total_hr", "睡眠分析 [Total] (hr)", 2),
    Col("sleep_core_hr", "睡眠分析 [コア] (hr)", 2),
    Col("sleep_deep_hr", "睡眠分析 [深い] (hr)", 2),
    Col("sleep_rem_hr", "睡眠分析 [REM] (hr)", 2),
    Col("sleep_awake_hr", "睡眠分析 [起きている] (hr)", 2),
)

WORKOUT_KIND, WORKOUT_START, WORKOUT_END, WORKOUT_DURATION = "Workout Type", "Start", "End", "Duration"
WORKOUT_COLUMNS = (
    Col("active_energy_kj", "アクティブエネルギー (kJ)", 1),
    Col("avg_hr", "平均心拍数 (count/min)", 1),
    Col("max_hr", "最大心拍数 (count/min)", 1),
    Col("distance_km", "距離 (km)", 2),
    Col("avg_speed_kmh", "平均速度 (km/hr)", 2),
    Col("steps", "ステップカウント", None),
)

DAILY_FIELDS = tuple(c.field for c in DAILY_COLUMNS) + ("raw",)
WORKOUT_FIELDS = ("end", "duration_s") + tuple(c.field for c in WORKOUT_COLUMNS) + ("raw",)


# --------------------------------------------------------------------------- #
# 値の読み取り
# --------------------------------------------------------------------------- #


def normalize_header(text: str) -> str:
    """列名の比較用：前後の空白と BOM を除き、連続する空白を1つにする。"""
    return re.sub(r"\s+", " ", (text or "").replace("﻿", "")).strip()


def to_number(text: str | None, places: int | None):
    """'7.22695166233513' → Decimal('7.2')（places=1）、'8,123' → 8123（places=None）、'' → None。"""
    text = (text or "").strip().replace(",", "")
    if text == "":
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"数値ではありません：「{text}」")
    if not value.is_finite():
        raise ValueError(f"数値ではありません：「{text}」")
    if places is None:
        return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def to_datetime(text: str | None) -> datetime | None:
    text = (text or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            naive = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return timezone.make_aware(naive)  # settings.TIME_ZONE の時刻として扱う
    raise ValueError(f"日時が読み取れません：「{text}」")


def to_seconds(text: str | None) -> int | None:
    """'00:12:47' → 767、'12:47' → 767。"""
    text = (text or "").strip()
    if not text:
        return None
    parts = text.split(":")
    try:
        numbers = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"時間が読み取れません：「{text}」")
    if len(numbers) == 3:
        h, m, s = numbers
    elif len(numbers) == 2:
        h, (m, s) = 0, numbers
    else:
        raise ValueError(f"時間が読み取れません：「{text}」")
    return round(h * 3600 + m * 60 + s)


def kj_to_kcal(kj) -> Decimal | None:
    """表示用：kJ → kcal（小数1桁）。保存は kJ のまま。"""
    if kj is None:
        return None
    return (Decimal(str(kj)) / KJ_PER_KCAL).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def read_rows(text: str) -> tuple[list[str], list[tuple[int, dict]]]:
    """CSV を (列名のリスト, [(行番号, {列名: 値})]) にする。列名は正規化済み、名前のない列は捨てる。"""
    reader = csv.reader(io.StringIO(text))
    try:
        header = [normalize_header(h) for h in next(reader)]
    except StopIteration:
        raise ImportFileError("空のファイルです。")
    rows = []
    for line_no, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue  # 空行
        row = {h: (values[i] if i < len(values) else "") for i, h in enumerate(header) if h}
        rows.append((line_no, row))
    return [h for h in header if h], rows


def _numbers(row: dict, columns) -> dict:
    out = {}
    for col in columns:
        try:
            out[col.field] = to_number(row.get(col.header), col.places)
        except ValueError as e:
            raise ValueError(f"{col.header}：{e}")
    return out


# --------------------------------------------------------------------------- #
# 日次データ
# --------------------------------------------------------------------------- #


def parse_daily(text: str):
    headers, rows = read_rows(text)
    if DAILY_DATE_HEADER not in headers:
        raise ImportFileError(f"「{DAILY_DATE_HEADER}」列が見つかりません。日次データの CSV ではないようです。")
    parsed, skipped, duplicates = {}, [], []
    for line_no, row in rows:
        try:
            moment = to_datetime(row.get(DAILY_DATE_HEADER))
            if moment is None:
                raise ValueError("日付が空です")
            values = _numbers(row, DAILY_COLUMNS)
        except ValueError as e:
            skipped.append(SkippedLine(line_no, ",".join(row.values())[:200], str(e)))
            continue
        day = timezone.localtime(moment).date()
        if day in parsed:
            duplicates.append(day)  # 後の行を採用
        values["raw"] = row
        parsed[day] = values
    return parsed, skipped, duplicates


@transaction.atomic
def import_daily(user, text: str, *, name: str, dry_run: bool = False) -> ImportResult:
    parsed, skipped, duplicates = parse_daily(text)
    result = ImportResult(name=name, label="日次データ", skipped=skipped, duplicates_in_file=duplicates, dry_run=dry_run)
    existing = {d.date: d for d in DailyHealth.objects.filter(user=user, date__in=list(parsed))}
    to_create, to_update = [], []
    for day, values in sorted(parsed.items()):
        _upsert(existing.get(day), values, DAILY_FIELDS, result, to_create, to_update,
                lambda: DailyHealth(user=user, date=day, **values))
    if parsed:
        last = max(parsed)
        result.notes.append(f"最終日 {last:%Y-%m-%d} は途中のデータの可能性があります（次回の取り込みで上書きされます）。")
    if not dry_run:
        DailyHealth.objects.bulk_create(to_create)
        DailyHealth.objects.bulk_update(to_update, DAILY_FIELDS)
    return result


# --------------------------------------------------------------------------- #
# ワークアウト
# --------------------------------------------------------------------------- #


def parse_workouts(text: str):
    headers, rows = read_rows(text)
    missing = [h for h in (WORKOUT_KIND, WORKOUT_START) if h not in headers]
    if missing:
        raise ImportFileError(f"「{'」「'.join(missing)}」列が見つかりません。ワークアウトの CSV ではないようです。")
    parsed, skipped, duplicates = {}, [], []
    for line_no, row in rows:
        try:
            kind = (row.get(WORKOUT_KIND) or "").strip()
            start = to_datetime(row.get(WORKOUT_START))
            if not kind or start is None:
                raise ValueError("種類または開始日時が空です")
            end = to_datetime(row.get(WORKOUT_END))
            duration = to_seconds(row.get(WORKOUT_DURATION))
            if duration is None and end is not None:
                duration = int((end - start).total_seconds())
            values = {"end": end, "duration_s": duration, **_numbers(row, WORKOUT_COLUMNS)}
        except ValueError as e:
            skipped.append(SkippedLine(line_no, ",".join(row.values())[:200], str(e)))
            continue
        key = (kind[:64], start)
        if key in parsed:
            duplicates.append(f"{kind} {timezone.localtime(start):%Y-%m-%d %H:%M}")
        values["raw"] = row
        parsed[key] = values
    return parsed, skipped, duplicates


@transaction.atomic
def import_workouts(user, text: str, *, name: str, dry_run: bool = False) -> ImportResult:
    parsed, skipped, duplicates = parse_workouts(text)
    result = ImportResult(name=name, label="ワークアウト", skipped=skipped, duplicates_in_file=duplicates, dry_run=dry_run)
    starts = [start for _, start in parsed]
    existing = {
        (w.kind, w.start): w
        for w in Workout.objects.filter(user=user, start__in=starts)
    }
    to_create, to_update = [], []
    for (kind, start), values in sorted(parsed.items(), key=lambda kv: kv[0][1]):
        _upsert(existing.get((kind, start)), values, WORKOUT_FIELDS, result, to_create, to_update,
                lambda: Workout(user=user, kind=kind, start=start, **values))
    if not dry_run:
        Workout.objects.bulk_create(to_create)
        Workout.objects.bulk_update(to_update, WORKOUT_FIELDS)
    return result


def _upsert(record, values, fields, result, to_create, to_update, make):
    """既存があれば値を比べて上書き、無ければ新規。件数を result に数える。"""
    if record is None:
        to_create.append(make())
        result.created += 1
        return
    result.updated += 1
    if any(getattr(record, f) != values[f] for f in fields):
        result.changed += 1
        for f in fields:
            setattr(record, f, values[f])
        to_update.append(record)


# --------------------------------------------------------------------------- #
# ファイル単位の入口
# --------------------------------------------------------------------------- #


def csv_kind(name: str) -> str | None:
    """ファイル名（フォルダ部分は無視）の先頭で種類を判別する。対象外は None。"""
    base = PurePosixPath(name.replace("\\", "/")).name
    if not base.lower().endswith(".csv"):
        return None
    if base.startswith(DAILY_PREFIX):
        return "daily"
    if base.startswith(WORKOUTS_PREFIX):
        return "workouts"
    return None


def import_csv(user, name: str, data: bytes, *, dry_run: bool = False) -> ImportResult:
    kind = csv_kind(name)
    if kind is None:
        raise ImportFileError(
            f"「{name}」は対象外の CSV です。ファイル名が {DAILY_PREFIX}… か {WORKOUTS_PREFIX}… の CSV を指定してください。"
        )
    text = common.decode(data, MAX_CSV_BYTES)
    base = PurePosixPath(name.replace("\\", "/")).name
    if kind == "daily":
        return import_daily(user, text, name=base, dry_run=dry_run)
    return import_workouts(user, text, name=base, dry_run=dry_run)


def import_zip(user, data: bytes, *, name: str = "export.zip", dry_run: bool = False) -> tuple[list[ImportResult], int]:
    """zip 内の対象 CSV をすべて取り込む。戻り値は (結果のリスト, 無視したファイル数)。

    日次 → ワークアウトの順、同じ種類はファイル名順に取り込む（後のファイルが優先）。
    """
    if len(data) > MAX_ZIP_BYTES:
        raise ImportFileError(f"zip が大きすぎます（上限 {MAX_ZIP_BYTES // 1024 // 1024}MB）。")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportFileError(f"「{name}」は zip として読めません。")
    targets, ignored = [], 0
    for info in archive.infolist():
        if info.is_dir():
            continue
        base = PurePosixPath(info.filename).name
        kind = csv_kind(info.filename)
        if kind is None or base.startswith("._"):  # macOS が付ける ._ ファイルも無視
            ignored += 1
            continue
        if info.file_size > MAX_CSV_BYTES:
            raise ImportFileError(f"zip 内の「{base}」が大きすぎます。")
        targets.append((0 if kind == "daily" else 1, base, info))
    if not targets:
        raise ImportFileError(
            f"「{name}」の中に {DAILY_PREFIX}… / {WORKOUTS_PREFIX}… の CSV が見つかりません。"
        )
    results = [import_csv(user, info.filename, archive.read(info), dry_run=dry_run) for _, _, info in sorted(targets)]
    return results, ignored


def import_file(user, name: str, data: bytes, *, dry_run: bool = False) -> tuple[list[ImportResult], int]:
    """zip か CSV かを判別して取り込む（コマンド・画面の共通入口）。"""
    if name.lower().endswith(".zip"):
        return import_zip(user, data, name=name, dry_run=dry_run)
    return [import_csv(user, name, data, dry_run=dry_run)], 0
