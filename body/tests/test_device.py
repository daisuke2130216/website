"""PC用 / スマホ用テンプレートの切り替えのテスト。"""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from body.device import COOKIE_NAME, MOBILE, PC, detect_from_user_agent

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
ANDROID_PHONE = "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
ANDROID_TABLET = "Mozilla/5.0 (Linux; Android 15; Pixel Tablet) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
IPAD = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


class UserAgentTests(TestCase):
    def test_detection(self):
        self.assertEqual(detect_from_user_agent(IPHONE), MOBILE)
        self.assertEqual(detect_from_user_agent(ANDROID_PHONE), MOBILE)
        self.assertEqual(detect_from_user_agent(ANDROID_TABLET), PC)
        self.assertEqual(detect_from_user_agent(IPAD), PC)
        self.assertEqual(detect_from_user_agent(WINDOWS), PC)
        self.assertEqual(detect_from_user_agent(""), PC)


class TemplateSwitchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="pw-123456789")
        self.client.force_login(self.user)

    def get(self, url, ua, **params):
        return self.client.get(url, params, headers={"user-agent": ua})

    def test_same_view_renders_device_specific_template(self):
        for name in ("body:dashboard", "body:import"):
            with self.subTest(name=name):
                url = reverse(name)
                template = name.split(":")[1]
                self.assertTemplateUsed(self.get(url, IPHONE), f"mobile/body/{template}.html")
                self.assertTemplateUsed(self.get(url, WINDOWS), f"pc/body/{template}.html")

    def test_mobile_page_does_not_load_chart_library(self):
        self.assertNotContains(self.get(reverse("body:dashboard"), IPHONE), "chart.umd")
        self.assertContains(self.get(reverse("body:dashboard"), WINDOWS), "chart.umd")

    def test_manual_override_is_remembered_in_cookie(self):
        res = self.get(reverse("body:dashboard"), IPHONE, view="pc")
        self.assertTemplateUsed(res, "pc/body/dashboard.html")
        self.assertEqual(res.cookies[COOKIE_NAME].value, "pc")
        # 次のリクエスト（クエリ無し）も cookie によって PC 表示のまま
        self.assertTemplateUsed(self.get(reverse("body:import"), IPHONE), "pc/body/import.html")
        # ?view=auto で cookie を消し、User-Agent 判定に戻る
        res = self.get(reverse("body:dashboard"), IPHONE, view="auto")
        self.assertTemplateUsed(res, "mobile/body/dashboard.html")
        self.assertEqual(res.cookies[COOKIE_NAME].value, "")

    def test_invalid_override_is_ignored(self):
        self.assertTemplateUsed(self.get(reverse("body:dashboard"), IPHONE, view="tv"), "mobile/body/dashboard.html")

    def test_vary_header_prevents_cache_mixups(self):
        vary = self.get(reverse("body:dashboard"), WINDOWS)["Vary"]
        self.assertIn("User-Agent", vary)
        self.assertIn("Cookie", vary)

    def test_login_page_also_switches(self):
        self.client.logout()
        self.assertTemplateUsed(self.get(reverse("login"), IPHONE), "mobile/registration/login.html")
        self.assertTemplateUsed(self.get(reverse("login"), WINDOWS), "pc/registration/login.html")
