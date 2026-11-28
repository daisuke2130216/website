"""Health Auto Export のエクスポート（zip または CSV）を取り込む。

    python manage.py import_health_export HealthAutoExport.zip --user demo
    python manage.py import_health_export HealthAutoExport-2026-11-01-2026-11-28.csv Workouts-….csv
    python manage.py import_health_export export.zip --dry-run       # 保存せずに結果だけ見る

取り込み処理そのものは body/importers/health_export.py（/import/ 画面と共通）。
このコマンドは「ファイルを読んで渡し、結果を表示する」だけ。
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from body.importers import health_export
from body.importers.common import ImportFileError

from ._user import resolve_user


class Command(BaseCommand):
    help = "Health Auto Export の zip / CSV（日次データ・ワークアウト）を取り込みます。同じ日付・同じワークアウトは上書きします。"

    def add_arguments(self, parser):
        parser.add_argument("paths", nargs="+", help="zip または CSV のパス（複数可）")
        parser.add_argument("--user", help="取り込み先のユーザー名（ユーザーが1人だけなら省略可）")
        parser.add_argument("--dry-run", action="store_true", help="保存せずに結果だけ表示する")

    def handle(self, *args, paths, user, dry_run, **options):
        account = resolve_user(user)
        for path in map(Path, paths):
            if not path.is_file():
                raise CommandError(f"ファイルが見つかりません：{path}")
            try:
                results, ignored = health_export.import_file(account, path.name, path.read_bytes(), dry_run=dry_run)
            except ImportFileError as e:
                raise CommandError(str(e))
            for r in results:
                self.stdout.write(self.style.SUCCESS(f"{account.username}：{r.summary()}"))
                for note in r.notes:
                    self.stdout.write(f"  {note}")
                for s in r.skipped:
                    self.stdout.write(self.style.WARNING(f"  {s.line_no}行目：{s.reason}"))
            if ignored:
                self.stdout.write(f"  {path.name} 内の対象外のファイル {ignored}件は無視しました。")
