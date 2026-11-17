"""My account page, password change, sign out other devices, delete account; lot parsing."""
import re

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core import mail
from django.test import Client, TestCase, override_settings
from django_otp.plugins.otp_email.models import EmailDevice

from core import accounts
from core.models import Lot, Member, split_lots

STORAGES = {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
IP = {"HTTP_X_FORWARDED_FOR": "203.0.113.50"}


def sign_in(client, email="pat@example.com", password="trail-mix-2026!", remember=False):
    client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": email,
                                    "auth-password": password}, **IP)
    code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
    data = {"login_view-current_step": "token", "token-otp_token": code}
    if remember:
        data["token-remember"] = "on"
    client.post("/account/login/", data, **IP)


@override_settings(STORAGES=STORAGES, MEMBER_SIGNUP_NOTIFY=["office@example.com"], DEFAULT_FROM_ADDRESS="info@gbnt.us")
class AccountTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "trail-mix-2026!",
                                                         first_name="Pat", last_name="Camper", is_active=False)
        self.member = Member.objects.create(user=self.user, status=Member.Status.PENDING)
        Lot.objects.create(member=self.member, number="1099")
        Lot.objects.create(member=self.member, number="0926")
        accounts.approve(self.member)
        sign_in(self.client)

    def test_page_shows_details_read_only(self):
        r = self.client.get("/account/")
        self.assertContains(r, "Pat Camper")
        self.assertContains(r, "pat@example.com")
        self.assertContains(r, "0926, 1099")
        self.assertContains(r, "mailto:info@gbnt.us")
        self.assertContains(r, "Delete my account")
        self.assertNotContains(r, "<input type=\"text\"")          # nothing editable
        self.assertContains(self.client.get("/"), 'href="/account/">My account')

    def test_requires_sign_in(self):
        r = Client().get("/account/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/account/login/", r["Location"])

    def test_change_password_signs_out_other_devices(self):
        other = Client()
        sign_in(other)
        self.assertEqual(other.get("/account/").status_code, 200)
        r = self.client.post("/account/password/change/", {"old_password": "trail-mix-2026!",
                             "new_password1": "new-trail-27!", "new_password2": "new-trail-27!"}, follow=True)
        self.assertContains(r, "Password changed")
        self.assertEqual(self.client.get("/account/").status_code, 200)    # this device stays in
        self.assertEqual(other.get("/account/").status_code, 302)          # others are out
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("new-trail-27!"))

    def test_sign_out_other_devices_and_forget_remembered_ones(self):
        other = Client()
        sign_in(other, remember=True)
        cookie = next(c for k, c in other.cookies.items() if k.startswith("remember-cookie_"))
        old_device = EmailDevice.objects.get(user=self.user).pk
        self.client.post("/account/sign-out-others/")
        self.assertEqual(self.client.get("/account/").status_code, 200)
        self.assertEqual(other.get("/account/").status_code, 302)
        self.assertNotEqual(EmailDevice.objects.get(user=self.user).pk, old_device)
        # the remembered device has to enter a code again
        fresh = Client()
        fresh.cookies[cookie.key] = cookie.value
        r = fresh.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                           "auth-password": "trail-mix-2026!"}, **IP)
        self.assertContains(r, "token-otp_token")

    def test_delete_account_needs_password(self):
        r = self.client.post("/account/delete/", {"password": "wrong"})
        self.assertContains(r, "password isn&#x27;t right")
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_delete_account_keeps_sign_on_names(self):
        from pages.models import NewsIndexPage, NewsPage, SignOn, visible_sign_ons
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        page = news.add_child(instance=NewsPage(title="A Letter"))
        SignOn.objects.create(page=page, user=self.user)
        other = Client()
        sign_in(other)
        r = self.client.post("/account/delete/", {"password": "trail-mix-2026!"}, follow=True)
        self.assertContains(r, "Your account has been deleted")
        self.assertFalse(get_user_model().objects.filter(email="pat@example.com").exists())
        self.assertFalse(Member.objects.exists())
        self.assertFalse(Lot.objects.exists())
        self.assertEqual(other.get("/account/").status_code, 302)
        s = SignOn.objects.get()
        self.assertIsNone(s.user)
        self.assertEqual(s.display_name, "Pat Camper")
        self.assertEqual([x.display_name for x in visible_sign_ons(page)], ["Pat Camper"])
        office = mail.outbox[-1]
        self.assertEqual(office.to, ["office@example.com"])
        self.assertIn("deleted their account", office.subject)
        self.assertIn("0926, 1099", office.body)

    def test_members_kept_out_of_two_factor_pages(self):
        for url in ["/account/two_factor/", "/account/two_factor/disable/", "/account/two_factor/backup/tokens/"]:
            r = self.client.get(url)
            self.assertEqual(r["Location"], "/account/", url)
        self.assertTrue(EmailDevice.objects.filter(user=self.user).exists())

    def test_staff_keep_two_factor_page_and_cannot_self_delete(self):
        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.client.get("/account/two_factor/").status_code, 200)
        r = self.client.get("/account/")
        self.assertContains(r, "Authenticator and backup codes")
        self.assertNotContains(r, "Delete my account")
        self.client.post("/account/delete/", {"password": "trail-mix-2026!"})
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())


class LotParsingTests(TestCase):
    def test_formats(self):
        for text in ["1099AND926", "1099 and 926", "1099, 926", "Lots #1099 & #926", "1099/926",
                     "1099-926", "1099 926", "1099and0926", "1099AND 926", "1099;926", "lot 1099, lot 926"]:
            self.assertEqual(split_lots(text), ["1099", "0926"], text)
        self.assertEqual(split_lots("86 & 87 and 378"), ["0086", "0087", "0378"])
        self.assertEqual(split_lots("B-7, 112"), ["B-7", "0112"])
        self.assertEqual(split_lots("112, 0112"), ["0112"])
        self.assertEqual(split_lots(" "), [])


@override_settings(STORAGES=STORAGES)
class SignupLotFieldTests(TestCase):
    def test_signup_splits_and_shows_prominent_hint(self):
        r = self.client.get("/account/signup/")
        self.assertContains(r, 'class="field-hint"')
        self.assertContains(r, "separated by commas")
        self.assertContains(r, 'placeholder="e.g. 1099, 926"')
        self.client.post("/account/signup/", {
            "first_name": "Pat", "last_name": "Camper", "email": "pat@example.com", "lots": "1099AND926",
            "password1": "trail-mix-2026!", "password2": "trail-mix-2026!", "website": ""}, **IP)
        self.assertEqual(sorted(Lot.objects.values_list("number", flat=True)), ["0926", "1099"])


@override_settings(STORAGES=STORAGES)
class AdminMemberTests(TestCase):
    def setUp(self):
        from django_otp.plugins.otp_totp.models import TOTPDevice
        from django_otp.oath import totp
        self.admin = get_user_model().objects.create_superuser("gbntadmin", "s@example.com", "correct-horse-9")
        d = TOTPDevice.objects.create(user=self.admin, name="default", confirmed=True)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                             "auth-password": "correct-horse-9"}, **IP)
        self.client.post("/account/login/", {"login_view-current_step": "token",
                                             "token-otp_token": str(totp(d.bin_key)).zfill(6)}, **IP)
        self.user = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "x-trail-2026!",
                                                         first_name="Pat", last_name="Camper", is_active=False)
        self.member = Member.objects.create(user=self.user, status=Member.Status.PENDING)
        Lot.objects.create(member=self.member, number="174")

    def form(self, status, lots=("0174",)):
        data = {"status": status, "phone": "", "lots-TOTAL_FORMS": str(len(lots)), "lots-INITIAL_FORMS": "1",
                "lots-MIN_NUM_FORMS": "0", "lots-MAX_NUM_FORMS": "1000"}
        lot = Lot.objects.get(member=self.member)
        for i, n in enumerate(lots):
            data[f"lots-{i}-number"] = n
            data[f"lots-{i}-member"] = str(self.member.pk)
            if i == 0:
                data[f"lots-{i}-id"] = str(lot.pk)
        return data

    def test_lots_padded_however_entered(self):
        self.assertEqual(Lot.objects.get().number, "0174")
        self.client.post(f"/admin/core/member/{self.member.pk}/change/", self.form("pending", ["175"]))
        self.assertEqual(list(Lot.objects.values_list("number", flat=True)), ["0175"])

    def test_manual_approved_status_warns(self):
        r = self.client.post(f"/admin/core/member/{self.member.pk}/change/", self.form("approved"), follow=True)
        self.assertContains(r, "marked Approved, but their login isn")
        self.assertContains(r, "use the Approve action")
        self.assertContains(r, "Login on")
        self.member.refresh_from_db()
        self.assertEqual(self.member.status, Member.Status.APPROVED)      # still saved, as asked
        self.assertFalse(self.member.user.is_active)

    def test_approve_action_gives_no_warning(self):
        r = self.client.post("/admin/core/member/", {"action": "approve_members", "_selected_action": [self.member.pk]},
                             follow=True)
        self.assertContains(r, "Approved 1.")
        self.assertNotContains(r, "login isn")
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_paused_email_says_us(self):
        accounts.approve(self.member)
        mail.outbox.clear()
        accounts.remove_lot(self.member, "0174")
        self.assertIn("contact us and we can restore your access", mail.outbox[-1].body)


@override_settings(STORAGES=STORAGES)
class SignInCodeTests(TestCase):
    def test_sign_in_code_lasts_24_hours(self):
        from datetime import timedelta
        from unittest import mock
        from django.utils import timezone
        user = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "trail-mix-2026!",
                                                    first_name="Pat", last_name="Camper", is_active=False)
        m = Member.objects.create(user=user, status=Member.Status.PENDING)
        Lot.objects.create(member=m, number="1099")
        accounts.approve(m)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                             "auth-password": "trail-mix-2026!"}, **IP)
        self.assertIn("good for 24 hours", mail.outbox[-1].body)
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        later = timezone.now() + timedelta(hours=23)
        with mock.patch("django.utils.timezone.now", return_value=later):
            self.client.post("/account/login/", {"login_view-current_step": "token", "token-otp_token": code}, **IP)
        self.assertEqual(self.client.get("/account/").status_code, 200)
