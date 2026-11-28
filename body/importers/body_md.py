"""「体組成ログ.md」の取り込み。

アプリは表示専用で、体組成の正本はこのファイル。取り込みは「ファイルの内容で上書き」する：
同じ日付が既にあれば上書きするので、同じファイルを何度取り込んでも結果は同じになる。

このモジュールはビュー（アップロード画面）と managementコマンドの両方から呼ばれる。
リクエストやファイルパスは知らず、「テキスト」と「ユーザー」だけを受け取る。

    parse(text)                 → ParseResult（読み取った行・読み取れなかった行）。DB に触れない
    import_text(user, text)     → ImportResult（新規・上書き件数など）。parse して保存する

読み取りのルール
  ファイルは AI が追記してきたもので書き方が揃っていない。例：
    | 2026-09-18 | 83.0 kg | 28.7 | 26.6% | 57.8 kg | 3.2 kg | 14.0 | 1,720 kcal | 44歳 | 52.1% |
    * **10/01**: `| 2026-10-01 | 81.4 kg | 28.2 | ... | 52.4% |`
    \\| 2026-10-02 \\| 81.0 kg \\| ...            ← Markdown のエスケープ入り
  そこで書式ごとに分岐せず、
    1. 全角を半角にそろえ（NFKC）、バックスラッシュ・バッククォート・* を取り除く
    2. 「| YYYY-MM-DD |」を含む行を探し、その日付から後ろを | で区切る
  という1つの方法で全形式を読む。日付を含まない行（見出し・説明文・表の区切り線）は無視する。

  列の順番は常に：日付・体重・BMI・体脂肪率・筋肉量・推定骨量・内臓脂肪レベル・基礎代謝・体内年齢・体水分率
  値の「未記録」「-」「—」と空欄は空（None）。単位（kg, %, kcal, 歳）とカンマは取り除く。

  すべての値が空の行（例：| 2026-09-21 | 未記録 | - | - | ...）は「未記録の日」として数えるだけで保存しない。
  空の行で既存の記録を消してしまわないため。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction

from body.models import BodyComposition

# (モデルのフィールド名, 表示名, 整数か, 最小, 最大)。並びがファイルの列順。
COLUMNS: tuple[tuple[str, str, bool, float, float], ...] = (
    ("weight", "体重", False, 20, 300),
    ("bmi", "BMI", False, 10, 60),
    ("body_fat", "体脂肪率", False, 1, 70),
    ("muscle_mass", "筋肉量", False, 5, 150),
    ("bone_mass", "推定骨量", False, 0.5, 10),
    ("visceral_fat", "内臓脂肪レベル", False, 1, 60),
    ("bmr", "基礎代謝", True, 500, 5000),
    ("body_age", "体内年齢", True, 10, 120),
    ("body_water", "体水分率", False, 20, 80),
)
FIELDS = tuple(c[0] for c in COLUMNS)

ROW_START = re.compile(r"\|\s*(\d{4}-\d{2}-\d{2})\s*\|")
REMOVE_CHARS = str.maketrans("", "", "\\`*")
EMPTY_VALUES = {"", "未記録", "-", "—", "–", "−", "n/a", "N/A"}
UNIT_RE = re.compile(r"(kg|kcal|%|歳|才)$", re.IGNORECASE)
MAX_BYTES = 2 * 1024 * 1024


@dataclass
class ParsedRow:
    line_no: int
    date: date
    values: dict  # フィールド名 → Decimal / int / None

    @property
    def is_empty(self) -> bool:
        return all(v is None for v in self.values.values())


@dataclass
class SkippedLine:
    line_no: int
    text: str
    reason: str


@dataclass
class ParseResult:
    rows: list[ParsedRow] = field(default_factory=list)
    skipped: list[SkippedLine] = field(default_factory=list)
    duplicates_in_file: list[date] = field(default_factory=list)  # ファイル内で同じ日付が2回以上（後の行を採用）


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0  # 既存の日付を上書きした件数
    changed: int = 0  # そのうち値が実際に変わった件数
    empty_days: list[date] = field(default_factory=list)
    skipped: list[SkippedLine] = field(default_factory=list)
    duplicates_in_file: list[date] = field(default_factory=list)
    dry_run: bool = False

    @property
    def imported(self) -> int:
        return self.created + self.updated

    def summary(self) -> str:
        head = "（試行のみ・保存していません）" if self.dry_run else ""
        return (
            f"{head}取り込み {self.imported}件（新規 {self.created}件・上書き {self.updated}件、"
            f"うち値の変更 {self.changed}件）／未記録の日 {len(self.empty_days)}件／"
            f"読み取れなかった行 {len(self.skipped)}件"
        )


class ImportFileError(ValueError):
    """ファイルとして読めない（サイズ超過・文字コード不明など）。"""


# --------------------------------------------------------------------------- #
# 読み取り（DB に触れない）
# --------------------------------------------------------------------------- #


def decode(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise ImportFileError(f"ファイルが大きすぎます（上限 {MAX_BYTES // 1024 // 1024}MB）。")
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportFileError("文字コードを判別できません。UTF-8 で保存したファイルを指定してください。")


def clean_line(line: str) -> str:
    """全角→半角（NFKC）にそろえ、Markdown の記号（\\ ` *）を取り除く。"""
    return unicodedata.normalize("NFKC", line).translate(REMOVE_CHARS)


def parse_value(text: str, integer: bool):
    """'1,720 kcal' → 1720、'26.6%' → Decimal('26.6')、'未記録' / '-' → None。不正なら ValueError。"""
    text = text.strip()
    if text in EMPTY_VALUES:
        return None
    number = UNIT_RE.sub("", text.replace(",", "").replace(" ", "")).strip()
    if number in EMPTY_VALUES:
        return None
    try:
        value = Decimal(number)
    except InvalidOperation:
        raise ValueError(f"数値ではありません：「{text}」")
    if integer:
        if value != value.to_integral_value():
            raise ValueError(f"整数ではありません：「{text}」")
        return int(value)
    return value.quantize(Decimal("0.1"))


def parse_line(line: str):
    """1行を読む。対象外の行は None、読めた行は (date, values)、読めない行は ValueError。"""
    cleaned = clean_line(line)
    m = ROW_START.search(cleaned)
    if not m:
        return None
    try:
        day = date.fromisoformat(m.group(1))
    except ValueError:
        raise ValueError(f"日付が正しくありません：「{m.group(1)}」")

    cells = [c.strip() for c in cleaned[m.end():].split("|")]
    while cells and cells[-1] == "":  # 行末の | の後ろ
        cells.pop()
    if len(cells) != len(COLUMNS):
        raise ValueError(f"列の数が {len(cells) + 1} 列です（日付を含め {len(COLUMNS) + 1} 列のはず）")

    values = {}
    for (name, label, integer, lo, hi), cell in zip(COLUMNS, cells):
        try:
            v = parse_value(cell, integer)
        except ValueError as e:
            raise ValueError(f"{label}：{e}")
        if v is not None and not (lo <= v <= hi):
            raise ValueError(f"{label}の値が範囲外です：「{cell}」（{lo}〜{hi}）")
        values[name] = v
    return day, values


def parse(text: str) -> ParseResult:
    result = ParseResult()
    seen: dict[date, int] = {}
    for line_no, line in enumerate(text.splitlines(), start=1):
        try:
            parsed = parse_line(line)
        except ValueError as e:
            result.skipped.append(SkippedLine(line_no, line.strip(), str(e)))
            continue
        if parsed is None:
            continue
        day, values = parsed
        if day in seen:
            # ファイル内の重複：後に書かれた行（追記された新しい方）を採用する
            result.duplicates_in_file.append(day)
            result.rows[seen[day]] = ParsedRow(line_no, day, values)
        else:
            seen[day] = len(result.rows)
            result.rows.append(ParsedRow(line_no, day, values))
    return result


# --------------------------------------------------------------------------- #
# 保存
# --------------------------------------------------------------------------- #


@transaction.atomic
def import_text(user, text: str, *, dry_run: bool = False) -> ImportResult:
    """テキストを読み取り、user の体組成として保存する（同じ日付は上書き）。"""
    parsed = parse(text)
    result = ImportResult(skipped=parsed.skipped, duplicates_in_file=parsed.duplicates_in_file, dry_run=dry_run)

    rows = [r for r in parsed.rows if not r.is_empty]
    result.empty_days = [r.date for r in parsed.rows if r.is_empty]
    existing = {b.date: b for b in BodyComposition.objects.filter(user=user, date__in=[r.date for r in rows])}

    to_create, to_update = [], []
    for row in rows:
        record = existing.get(row.date)
        if record is None:
            to_create.append(BodyComposition(user=user, date=row.date, **row.values))
            continue
        result.updated += 1
        if any(getattr(record, f) != row.values[f] for f in FIELDS):
            result.changed += 1
            for f in FIELDS:  # 空欄も含めてファイルの内容で上書き（正本はファイル）
                setattr(record, f, row.values[f])
            to_update.append(record)
    result.created = len(to_create)

    if not dry_run:
        BodyComposition.objects.bulk_create(to_create)
        BodyComposition.objects.bulk_update(to_update, FIELDS)
    return result


def import_bytes(user, data: bytes, *, dry_run: bool = False) -> ImportResult:
    return import_text(user, decode(data), dry_run=dry_run)
