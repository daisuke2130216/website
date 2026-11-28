"""取り込み処理で共通に使う結果の型とヘルパー。

体組成ログ（body_md）・Health Auto Export（health_export）のどちらも、
ファイル1つにつき ImportResult を1つ返す。画面とコマンドはこの型だけを見て表示する。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


class ImportFileError(ValueError):
    """ファイルとして読めない（サイズ超過・文字コード不明・必要な列がない など）。"""


@dataclass
class SkippedLine:
    line_no: int
    text: str
    reason: str


@dataclass
class ImportResult:
    name: str = ""  # ファイル名（zip の中のファイルならその名前）
    label: str = ""  # 種類（体組成ログ / 日次データ / ワークアウト）
    created: int = 0
    updated: int = 0  # 既存の記録を上書きした件数
    changed: int = 0  # そのうち値が実際に変わった件数
    skipped: list[SkippedLine] = field(default_factory=list)
    empty_days: list[date] = field(default_factory=list)  # 体組成ログの「未記録」の日
    duplicates_in_file: list = field(default_factory=list)  # ファイル内で重複した日付・ワークアウト（後の行を採用）
    notes: list[str] = field(default_factory=list)
    dry_run: bool = False

    @property
    def imported(self) -> int:
        return self.created + self.updated

    def summary(self) -> str:
        head = "（試行のみ・保存していません）" if self.dry_run else ""
        text = (
            f"{head}{self.label}「{self.name}」：取り込み {self.imported}件（新規 {self.created}件・"
            f"上書き {self.updated}件、うち値の変更 {self.changed}件）／読み取れなかった行 {len(self.skipped)}件"
        )
        if self.empty_days:
            text += f"／未記録の日 {len(self.empty_days)}件"
        return text


def decode(data: bytes, max_bytes: int) -> str:
    """UTF-8（BOM 付き可）を優先し、だめなら Shift_JIS（cp932）で読む。"""
    if len(data) > max_bytes:
        raise ImportFileError(f"ファイルが大きすぎます（上限 {max_bytes // 1024 // 1024}MB）。")
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportFileError("文字コードを判別できません。UTF-8 で保存したファイルを指定してください。")
