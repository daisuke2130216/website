from datetime import timedelta
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from body.models import BodyComposition, DailyHealth, Workout


class LoginRequiredTests(TestCase):
    def test_every_page_requires_login(self):
        urls = [reverse("body:dashboard"), reverse("body:import")]
        for url in urls:
            with self.subTest(url=url):
                res = self.client.get(url)
                self.assertRedirects(res, f"{reverse('login')}?next={url}")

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


class DisplayOnlyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("demo", password="pw-123456789")
        self.client.force_login(self.user)

    def test_input_pages_are_gone(self):
        for url in ("/record/", f"/record/{timezone.localdate().isoformat()}/"):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_dashboard_with_no_data(self):
        for ua in ("iPhone", "Windows"):
            res = self.client.get(reverse("body:dashboard"), headers={"user-agent": ua})
            self.assertEqual(res.status_code, 200)
            self.assertContains(res, "まだ記録がありません")

    def test_dashboard_shows_all_body_metrics(self):
        BodyComposition.objects.create(user=self.user, date=timezone.localdate(), weight=83, bmi="28.7", body_fat="26.6",
                                       muscle_mass="57.8", bone_mass="3.2", visceral_fat=14, bmr=1720, body_age=44, body_water="52.1")
        for ua in ("iPhone", "Windows"):
            res = self.client.get(reverse("body:dashboard"), headers={"user-agent": ua})
            for text in ("BMI", "内臓脂肪レベル", "1,720", "体内年齢", "52.1"):
                self.assertContains(res, text)

    def test_other_users_records_are_not_shown(self):
        other = User.objects.create_user("other")
        BodyComposition.objects.create(user=other, date=timezone.localdate(), weight="61.3")
        self.assertNotContains(self.client.get(reverse("body:dashboard")), "61.3")

    def test_admin_is_read_only(self):
        self.user.is_staff = self.user.is_superuser = True
        self.user.save()
        self.assertEqual(self.client.get("/admin/body/bodycomposition/add/").status_code, 403)


class SeedCommandTests(TestCase):
    def test_seed_sample(self):
        out = StringIO()
        call_command("seed_sample", user="sample", days=30, stdout=out)
        self.assertIn("パスワード", out.getvalue())  # 新規ユーザーにはランダムなパスワードを表示
        user = User.objects.get(username="sample")
        self.assertGreater(BodyComposition.objects.filter(user=user).count(), 20)
        self.assertEqual(DailyHealth.objects.filter(user=user).count(), 30)
        self.assertTrue(Workout.objects.filter(user=user).exists())
        first = list(BodyComposition.objects.filter(user=user).values_list("date", "weight"))

        call_command("seed_sample", user="sample", days=30, stdout=StringIO())  # 作り直しても重複しない・同じ結果
        self.assertEqual(first, list(BodyComposition.objects.filter(user=user).values_list("date", "weight")))

        self.client.force_login(user)
        for ua in ("iPhone", "Windows"):
            for params in ({}, {"range": "365"}, {"start": "2026-01-01", "end": "2026-03-01"}):
                res = self.client.get(reverse("body:dashboard"), params, headers={"user-agent": ua})
                self.assertEqual(res.status_code, 200)
