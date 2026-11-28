"""アップロードされたファイルの種類を判別して、担当の取り込みモジュールに渡す。

    体組成ログ.md など（.md / .markdown / .txt） → body_md
    Health Auto Export の zip / CSV              → health_export（CSV はファイル名の先頭で判別）

/import/ 画面はこの関数だけを呼ぶ。画面は1つのまま、どのファイルを選んでも取り込める。
"""

from __future__ import annotations

from . import body_md, health_export
from .common import ImportFileError, ImportResult

TEXT_SUFFIXES = (".md", ".markdown", ".txt")


def import_upload(user, name: str, data: bytes, *, dry_run: bool = False) -> tuple[list[ImportResult], int]:
    """戻り値は (ファイルごとの結果, zip 内で無視したファイル数)。"""
    lower = name.lower()
    if lower.endswith(TEXT_SUFFIXES):
        return [body_md.import_bytes(user, data, dry_run=dry_run, name=name)], 0
    if lower.endswith((".zip", ".csv")):
        return health_export.import_file(user, name, data, dry_run=dry_run)
    raise ImportFileError(f"「{name}」は対応していない種類のファイルです（.md / .zip / .csv）。")
