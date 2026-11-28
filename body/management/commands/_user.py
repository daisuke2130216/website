"""取り込みコマンド共通：--user の解決。"""

from django.contrib.auth import get_user_model
from django.core.management.base import CommandError


def resolve_user(username: str | None):
    User = get_user_model()
    if username:
        try:
            return User.objects.get(username=username)
        except User.DoesNotExist:
            raise CommandError(f"ユーザー「{username}」がいません。")
    users = list(User.objects.all()[:2])
    if len(users) != 1:
        raise CommandError("ユーザーが複数（または0人）います。--user で指定してください。")
    return users[0]
