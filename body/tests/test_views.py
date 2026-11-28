from datetime import timedelta
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from body.models import BodyComposition, Exercise, Sleep


class LoginRequiredTests(TestCase):
    def test_every_page_requires_login(self):
        day = timezone.localdate().isoformat()
        urls = [
            reverse("body:dashboard"),
            reverse("body:record"),
            reverse("body:record_day", args=[day]),
        ]
        for url in urls:
            with self.subTest(url=url):
                res = self.client.get(url)
                self.assertRedirects(res, f"{reverse('login')}?next={url}")
        # POST 系も未ログインでは何もできない
        res = self.client.post(reverse("body:delete_daily", args=[day, "body"]))
        self.assertEqual(res.status_code, 302)

    def test_login_and_logout(self):
        User.objects.create_user("demo", password="pw-123456789")
        res = self.client.post(reverse("login"), {"username": "demo", "password": "pw-123456789"})
        self.assertRedirects(res, reverse("body:dashboard"))
        res = self.client.post(reverse("logout"))
        self.assertRedirects(res, reverse("login"))
        self.assertEqual(self.client.get(reverse("body:dashboard")).status_code, 302)

    def test_wrong_password_shows_error(self):
        User.objects.create_user("demo", password="pw-123456789")
        res = self.client.post(reverse("login"), {"username": "demo", "password": "nope"})
        self.assertContains(res, "正しくありません")


class RecordTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("demo", password="pw-123456789")
        self.client.force_login(self.user)
        self.today = timezone.localdate()

    def post_daily(self, url=None, **data):
        return self.client.post(url or reverse("body:record"), {"action": "daily", **data})

    def test_save_then_update_same_day(self):
        res = self.post_daily(weight="72.4", body_fat="21.0", sleep_hours="7")
        self.assertRedirects(res, reverse("body:record"))
        self.post_daily(weight="72.1")  # 2回目は上書き（重複しない）
        body = BodyComposition.objects.get(user=self.user, date=self.today)
        self.assertEqual(str(body.weight), "72.1")
        self.assertEqual(str(body.body_fat), "21.0")  # 空欄だった項目は変わらない
        self.assertEqual(BodyComposition.objects.count(), 1)
        self.assertEqual(Sleep.objects.get(user=self.user).hours, 7)

    def test_validation(self):
        res = self.post_daily(body_fat="20")  # 体重なしで体脂肪率だけ
        self.assertContains(res, "体重も入力してください")
        res = self.post_daily()
        self.assertContains(res, "1つ以上入力してください")
        res = self.post_daily(weight="500")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(BodyComposition.objects.exists())

    def test_past_day_and_future_day(self):
        yesterday = self.today - timedelta(days=1)
        url = reverse("body:record_day", args=[yesterday.isoformat()])
        self.assertRedirects(self.post_daily(url, sleep_hours="6.5"), url)
        self.assertTrue(Sleep.objects.filter(date=yesterday).exists())
        future = reverse("body:record_day", args=[(self.today + timedelta(days=1)).isoformat()])
        self.assertEqual(self.client.get(future).status_code, 404)
        self.assertEqual(self.client.get(reverse("body:record_day", args=["2026-13-40"])).status_code, 404)

    def test_add_and_delete_exercise(self):
        res = self.client.post(reverse("body:record"), {"action": "exercise", "kind": "hill_sprint", "minutes": "15"})
        self.assertRedirects(res, reverse("body:record"))
        ex = Exercise.objects.get(user=self.user)
        self.assertEqual((ex.kind, ex.minutes, ex.date), ("hill_sprint", 15, self.today))
        self.assertRedirects(self.client.post(reverse("body:delete_exercise", args=[ex.pk])), reverse("body:record"))
        self.assertFalse(Exercise.objects.exists())

    def test_exercise_validation(self):
        res = self.client.post(reverse("body:record"), {"action": "exercise", "kind": "walk", "minutes": "0"})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Exercise.objects.exists())

    def test_cannot_touch_other_users_records(self):
        other = User.objects.create_user("other")
        ex = Exercise.objects.create(user=other, date=self.today, kind="run", minutes=30)
        BodyComposition.objects.create(user=other, date=self.today, weight=60)
        self.assertEqual(self.client.post(reverse("body:delete_exercise", args=[ex.pk])).status_code, 404)
        self.client.post(reverse("body:delete_daily", args=[self.today.isoformat(), "body"]))
        self.assertTrue(BodyComposition.objects.filter(user=other).exists())
        self.assertNotContains(self.client.get(reverse("body:dashboard")), "60.0")

    def test_delete_daily(self):
        BodyComposition.objects.create(user=self.user, date=self.today, weight=70)
        Sleep.objects.create(user=self.user, date=self.today, hours=7)
        url = reverse("body:delete_daily", args=[self.today.isoformat(), "sleep"])
        self.assertEqual(self.client.get(url).status_code, 405)  # 削除は POST のみ
        self.client.post(url)
        self.assertFalse(Sleep.objects.exists())
        self.assertTrue(BodyComposition.objects.exists())
        self.assertEqual(self.client.post(reverse("body:delete_daily", args=[self.today.isoformat(), "x"])).status_code, 404)

    def test_dashboard_with_no_data(self):
        for ua in ("iPhone", "Windows"):
            res = self.client.get(reverse("body:dashboard"), headers={"user-agent": ua})
            self.assertEqual(res.status_code, 200)


class SeedCommandTests(TestCase):
    def test_seed_sample(self):
        out = StringIO()
        call_command("seed_sample", user="sample", days=30, stdout=out)
        self.assertIn("パスワード", out.getvalue())  # 新規ユーザーにはランダムなパスワードを表示
        user = User.objects.get(username="sample")
        self.assertGreater(BodyComposition.objects.filter(user=user).count(), 20)
        self.assertTrue(Exercise.objects.filter(user=user).exists())
        first = list(BodyComposition.objects.filter(user=user).values_list("date", "weight"))

        call_command("seed_sample", user="sample", days=30, stdout=StringIO())  # 作り直しても重複しない・同じ結果
        self.assertEqual(first, list(BodyComposition.objects.filter(user=user).values_list("date", "weight")))

        self.client.force_login(user)
        for ua in ("iPhone", "Windows"):
            for params in ({}, {"range": "365"}, {"start": "2026-01-01", "end": "2026-03-01"}):
                res = self.client.get(reverse("body:dashboard"), params, headers={"user-agent": ua})
                self.assertEqual(res.status_code, 200)
