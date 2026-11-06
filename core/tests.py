"""Run with: python manage.py test   (inside the container: docker compose exec app python manage.py test)"""
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from core.middleware import client_ip

LOGIN = "/account/login/"
STORAGES = {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}


def from_ip(ip):
    return {"HTTP_X_FORWARDED_FOR": ip}


@override_settings(STORAGES=STORAGES)
class LoginSecurityTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("gbntadmin", "a@example.com", "correct-horse-9")

    def password_step(self, password, ip="203.0.113.10"):
        return self.client.post(LOGIN, {
            "login_view-current_step": "auth",
            "auth-username": "gbntadmin",
            "auth-password": password,
        }, **from_ip(ip))

    def token_step(self, token, ip="203.0.113.10"):
        return self.client.post(LOGIN, {
            "login_view-current_step": "token",
            "token-otp_token": token,
        }, **from_ip(ip))

    def test_healthz(self):
        self.assertEqual(self.client.get("/healthz").json(), {"ok": True})

    def test_login_page_uses_site_template(self):
        r = self.client.get(LOGIN)
        self.assertNotContains(r, "Provide a template named")
        self.assertNotContains(r, "cdnjs.cloudflare.com")
        self.assertContains(r, "account.css")

    def test_admin_requires_login(self):
        r = self.client.get("/admin/", follow=True)
        self.assertEqual(r.redirect_chain[-1][0].split("?")[0], LOGIN)

    def test_admin_password_form_is_not_a_back_door(self):
        TOTPDevice.objects.create(user=self.user, name="default", confirmed=True)
        self.client.post("/admin/login/?next=/admin/",
                         {"username": "gbntadmin", "password": "correct-horse-9"}, **from_ip("203.0.113.10"))
        self.assertNotEqual(self.client.get("/admin/").status_code, 200)

    def test_password_alone_does_not_open_admin(self):
        self.password_step("correct-horse-9")      # no device yet: logged in, unverified
        r = self.client.get("/admin/")
        self.assertNotEqual(r.status_code, 200)

    def test_unverified_user_can_reach_setup_with_qr(self):
        self.password_step("correct-horse-9")
        r = self.client.get("/account/two_factor/setup/", follow=True)
        self.assertEqual(r.status_code, 200)
        self.client.post("/account/two_factor/setup/", {"setup_view-current_step": "welcome"})
        r = self.client.get("/account/two_factor/qrcode/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("svg", r["Content-Type"])

    def test_password_plus_code_opens_admin(self):
        device = TOTPDevice.objects.create(user=self.user, name="default", confirmed=True)
        r = self.password_step("correct-horse-9")
        self.assertContains(r, "token-otp_token")   # asks for the code next
        self.token_step(str(totp(device.bin_key)).zfill(6))
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_wrong_code_does_not_open_admin(self):
        TOTPDevice.objects.create(user=self.user, name="default", confirmed=True)
        self.password_step("correct-horse-9")
        self.token_step("000000")
        self.assertNotEqual(self.client.get("/admin/").status_code, 200)

    def test_lockout_blocks_attacker_ip_only(self):
        for _ in range(5):
            self.password_step("wrong", ip="198.51.100.66")
        # attacker's IP is now locked even with the right password
        r = self.password_step("correct-horse-9", ip="198.51.100.66")
        self.assertEqual(r.status_code, 429)
        # the real user from another IP is unaffected
        self.client.logout()
        r = self.password_step("correct-horse-9", ip="203.0.113.10")
        self.assertNotEqual(r.status_code, 429)
        self.assertTrue(r.wsgi_request.user.is_authenticated)


class ClientIPTests(TestCase):
    def test_uses_rightmost_forwarded_address(self):
        req = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 203.0.113.10", REMOTE_ADDR="172.18.0.1")
        self.assertEqual(client_ip(req), "203.0.113.10")

    def test_falls_back_to_remote_addr(self):
        req = RequestFactory().get("/", REMOTE_ADDR="172.18.0.1")
        self.assertEqual(client_ip(req), "172.18.0.1")
