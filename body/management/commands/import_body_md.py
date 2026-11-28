"""体組成ログ.md を取り込む。

    python manage.py import_body_md 体組成ログ.md --user demo
    python manage.py import_body_md 体組成ログ.md --dry-run      # 保存せずに結果だけ見る

取り込み処理そのものは body/importers/body_md.py（アップロード画面と共通）。
このコマンドは「ファイルを読んで渡し、結果を表示する」だけ。
"""

from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from body.importers import body_md


class Command(BaseCommand):
    help = "体組成ログ（Markdown）を取り込みます。同じ日付の記録は上書きします。"

    def add_arguments(self, parser):
        parser.add_argument("path", help="取り込むファイルのパス")
        parser.add_argument("--user", help="取り込み先のユーザー名（ユーザーが1人だけなら省略可）")
        parser.add_argument("--dry-run", action="store_true", help="保存せずに結果だけ表示する")

    def handle(self, *args, path, user, dry_run, **options):
        User = get_user_model()
        if user:
            try:
                account = User.objects.get(username=user)
            except User.DoesNotExist:
                raise CommandError(f"ユーザー「{user}」がいません。")
        else:
            users = list(User.objects.all()[:2])
            if len(users) != 1:
                raise CommandError("ユーザーが複数（または0人）います。--user で指定してください。")
            account = users[0]

        file = Path(path)
        if not file.is_file():
            raise CommandError(f"ファイルが見つかりません：{file}")
        try:
            result = body_md.import_bytes(account, file.read_bytes(), dry_run=dry_run)
        except body_md.ImportFileError as e:
            raise CommandError(str(e))

        self.stdout.write(self.style.SUCCESS(f"{account.username}：{result.summary()}"))
        if result.duplicates_in_file:
            days = "、".join(sorted({d.isoformat() for d in result.duplicates_in_file}))
            self.stdout.write(self.style.WARNING(f"ファイル内で日付が重複（後の行を採用）：{days}"))
        for s in result.skipped:
            self.stdout.write(self.style.WARNING(f"  {s.line_no}行目：{s.reason}\n    {s.text}"))
