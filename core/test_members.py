"""Member accounts: signup, email confirmation, approval, sign-in, suspension, password reset."""
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_totp.models import TOTPDevice
from django_otp.oath import totp

from core import accounts
from core.models import Lot, Member

STORAGES = {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
IP = {"HTTP_X_FORWARDED_FOR": "203.0.113.20"}
SIGNUP = {
    "first_name": "Pat", "last_name": "Camper", "email": "Pat@Example.com",
    "lots": "112, b-7 ,112", "password1": "trail-mix-2026!", "password2": "trail-mix-2026!", "website": "",
}


def code_in(message):
    return re.search(r"\b(\d{6})\b", message.body).group(1)


@override_settings(STORAGES=STORAGES, MEMBER_SIGNUP_NOTIFY=["office@example.com"])
class SignupTests(TestCase):
    def signup(self, **changes):
        return self.client.post("/account/signup/", {**SIGNUP, **changes}, **IP)

    def test_signup_creates_inactive_account_with_lots_and_emails_code(self):
        r = self.signup()
        self.assertRedirects(r, "/account/signup/verify/")
        m = Member.objects.get()
        self.assertEqual(m.user.email, "pat@example.com")           # lower-cased
        self.assertFalse(m.user.is_active)
        self.assertEqual(m.status, Member.Status.UNVERIFIED)
        self.assertEqual(sorted(Lot.objects.values_list("number", flat=True)), ["0112", "B-7"])  # tidied, no dupes
        self.assertEqual(m.signup_ip, "203.0.113.20")
        self.assertEqual(mail.outbox[0].to, ["pat@example.com"])
        self.assertNotEqual(m.email_code_hash, code_in(mail.outbox[0]))  # stored hashed

    def test_lot_required_and_validated(self):
        self.assertFormError(self.signup(lots=" , ").context["form"], "lots", "Enter at least one lot number.")
        self.assertTrue(self.signup(lots="ABCDEFGHIJKLM").context["form"].errors["lots"])
        self.assertFalse(Member.objects.exists())

    def test_password_rules(self):
        r = self.signup(password1="password", password2="password")
        self.assertTrue(r.context["form"].errors["password1"])
        r = self.signup(password2="different-one-99")
        self.assertTrue(r.context["form"].errors["password2"])

    def test_confirm_code_moves_to_pending_and_tells_office(self):
        self.signup()
        r = self.client.post("/account/signup/verify/", {"code": code_in(mail.outbox[0])})
        self.assertRedirects(r, "/account/signup/done/")
        self.assertEqual(Member.objects.get().status, Member.Status.PENDING)
        self.assertEqual(mail.outbox[-1].to, ["office@example.com"])
        self.assertIn("112", mail.outbox[-1].body)

    def test_wrong_codes_lock_then_new_code_works(self):
        self.signup()
        for _ in range(5):
            self.client.post("/account/signup/verify/", {"code": "000000"})
        r = self.client.post("/account/signup/verify/", {"code": code_in(mail.outbox[0])})
        self.assertContains(r, "Too many wrong tries")
        Member.objects.update(email_code_sent_at=timezone.now() - timedelta(minutes=2))
        self.client.post("/account/signup/verify/", {"resend": "1"})
        self.client.post("/account/signup/verify/", {"code": code_in(mail.outbox[-1])})
        self.assertEqual(Member.objects.get().status, Member.Status.PENDING)

    def resend(self):
        Member.objects.update(email_code_sent_at=timezone.now() - timedelta(minutes=2))   # past the cooldown
        self.client.post("/account/signup/verify/", {"resend": "1"})
        return code_in(mail.outbox[-1])

    def test_earlier_code_still_works_after_resend(self):
        self.signup()
        first = code_in(mail.outbox[0])
        second = self.resend()
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn("any of them works", mail.outbox[-1].body)
        self.assertNotEqual(Member.objects.get().earlier_codes, [])
        self.assertNotIn(first, str(Member.objects.get().earlier_codes))    # kept hashed
        self.assertNotEqual(first, second)
        r = self.client.post("/account/signup/verify/", {"code": first})
        self.assertRedirects(r, "/account/signup/done/")
        m = Member.objects.get()
        self.assertEqual(m.status, Member.Status.PENDING)
        self.assertEqual(m.earlier_codes, [])

    def test_newest_code_works_too(self):
        self.signup()
        newest = self.resend()
        self.client.post("/account/signup/verify/", {"code": newest})
        self.assertEqual(Member.objects.get().status, Member.Status.PENDING)

    def test_at_most_five_codes_work(self):
        self.signup()
        codes = [code_in(mail.outbox[0])] + [self.resend() for _ in range(5)]
        self.assertEqual(len(Member.objects.get().earlier_codes), 4)
        r = self.client.post("/account/signup/verify/", {"code": codes[0]})          # oldest of six: dropped
        self.assertContains(r, "isn&#x27;t right")
        self.client.post("/account/signup/verify/", {"code": codes[1]})
        self.assertEqual(Member.objects.get().status, Member.Status.PENDING)

    def test_earlier_code_expires_after_24_hours(self):
        self.signup()
        first = code_in(mail.outbox[0])
        self.resend()
        m = Member.objects.get()
        m.earlier_codes = [[h, (timezone.now() - timedelta(hours=25)).isoformat()] for h, _ in m.earlier_codes]
        m.save()
        r = self.client.post("/account/signup/verify/", {"code": first})
        self.assertContains(r, "isn&#x27;t right")

    def test_wrong_tries_count_across_codes_and_lockout_wipes_old_codes(self):
        self.signup()
        first = code_in(mail.outbox[0])
        for _ in range(3):
            self.client.post("/account/signup/verify/", {"code": "000000"})
        second = self.resend()                                  # doesn't reset the count
        for _ in range(2):
            r = self.client.post("/account/signup/verify/", {"code": "000000"})
        self.assertContains(r, "Too many wrong tries")
        self.assertContains(self.client.post("/account/signup/verify/", {"code": second}), "Too many wrong tries")
        fresh = self.resend()                                   # after lockout: a clean start
        self.assertEqual(Member.objects.get().earlier_codes, [])
        self.assertContains(self.client.post("/account/signup/verify/", {"code": first}), "isn&#x27;t right")
        self.client.post("/account/signup/verify/", {"code": fresh})
        self.assertEqual(Member.objects.get().status, Member.Status.PENDING)

    def test_code_lasts_24_hours(self):
        self.signup()
        self.assertIn("good for 24 hours", mail.outbox[0].body)
        Member.objects.update(email_code_sent_at=timezone.now() - timedelta(hours=25))
        r = self.client.post("/account/signup/verify/", {"code": code_in(mail.outbox[0])})
        self.assertContains(r, "expired")
        Member.objects.update(email_code_sent_at=timezone.now() - timedelta(hours=23))
        self.client.post("/account/signup/verify/", {"code": code_in(mail.outbox[0])})
        self.assertEqual(Member.objects.get().status, Member.Status.PENDING)

    def test_signing_in_unconfirmed_sends_new_code_and_returns_to_code_page(self):
        self.signup()
        old_code = code_in(mail.outbox[0])
        other = Client()                                   # e.g. their phone, later on
        Member.objects.update(email_code_sent_at=timezone.now() - timedelta(hours=30))
        r = other.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                           "auth-password": SIGNUP["password1"]}, **IP)
        self.assertRedirects(r, "/account/signup/verify/", fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 2)
        r = other.get("/account/signup/verify/")
        self.assertContains(r, "emailed you a new code")
        self.assertContains(r, "pat@example.com")
        self.assertEqual(other.post("/account/signup/verify/", {"code": old_code}).status_code, 200)  # old one is dead
        other.post("/account/signup/verify/", {"code": code_in(mail.outbox[1])})
        self.assertEqual(Member.objects.get().status, Member.Status.PENDING)

    def test_signing_in_unconfirmed_right_after_signup_does_not_spam(self):
        self.signup()
        r = Client().post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                              "auth-password": SIGNUP["password1"]}, **IP, follow=True)
        self.assertContains(r, "emailed you a code a moment ago")
        self.assertEqual(len(mail.outbox), 1)

    def test_unconfirmed_with_wrong_password_learns_nothing(self):
        self.signup()
        Member.objects.update(email_code_sent_at=timezone.now() - timedelta(hours=1))
        r = Client().post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                              "auth-password": "wrong-password-1"}, **IP)
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "confirm")
        self.assertEqual(len(mail.outbox), 1)

    def test_existing_email_gets_same_screen_and_a_notice(self):
        get_user_model().objects.create_user("pat@example.com", "pat@example.com", "x-x-x-x-x-9")
        r = self.signup()
        self.assertRedirects(r, "/account/signup/sent/")
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertIn("already has one", mail.outbox[0].body)

    def test_unconfirmed_signup_can_be_redone(self):
        self.signup()
        self.client.session.flush()
        self.signup(first_name="Patricia")
        self.assertEqual(Member.objects.get().user.first_name, "Patricia")

    def test_signups_rate_limited_per_ip(self):
        for i in range(5):
            self.signup(email=f"p{i}@example.com")
        r = self.signup(email="p9@example.com")
        self.assertContains(r, "Too many signups")

    def test_honeypot(self):
        self.signup(website="http://spam")
        self.assertFalse(Member.objects.exists())


@override_settings(STORAGES=STORAGES)
class MemberSignInTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "trail-mix-2026!",
                                                         first_name="Pat", is_active=False)
        self.member = Member.objects.create(user=self.user, status=Member.Status.PENDING)
        Lot.objects.create(member=self.member, number="112")

    def password_step(self, email="pat@example.com", password="trail-mix-2026!", ip="203.0.113.20"):
        return self.client.post("/account/login/", {
            "login_view-current_step": "auth", "auth-username": email, "auth-password": password,
        }, HTTP_X_FORWARDED_FOR=ip)

    def token_step(self, token, remember=False):
        data = {"login_view-current_step": "token", "token-otp_token": token}
        if remember:
            data["token-remember"] = "on"
        return self.client.post("/account/login/", data, **IP)

    def test_pending_member_told_to_wait_and_not_locked_out(self):
        for _ in range(7):
            r = self.password_step()
        self.assertEqual(r.status_code, 200)               # not the 429 lockout
        self.assertContains(r, "waiting for approval")
        self.assertFalse(r.wsgi_request.user.is_authenticated)

    def test_approval_activates_and_emails_member(self):
        accounts.approve(self.member)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertTrue(EmailDevice.objects.filter(user=self.user, confirmed=True).exists())
        self.assertIn("approved", mail.outbox[-1].body)

    def test_new_device_needs_emailed_code(self):
        accounts.approve(self.member)
        mail.outbox.clear()
        r = self.password_step(email="PAT@example.com")      # email is case-insensitive
        self.assertContains(r, "token-otp_token")
        self.assertEqual(mail.outbox[0].subject, "Your GBNT Working Group sign-in code")
        self.assertEqual(self.client.get("/members/").status_code, 302)   # not in yet
        self.token_step(code_in(mail.outbox[0]), remember=True)
        r = self.client.get("/members/")
        self.assertContains(r, "Welcome, Pat")
        self.assertContains(r, "112")

    def past_cooldown(self):
        EmailDevice.objects.update(last_generated_timestamp=timezone.now() - timedelta(minutes=2))

    def test_second_try_resends_the_same_code(self):
        accounts.approve(self.member)
        mail.outbox.clear()
        self.password_step()
        first = code_in(mail.outbox[0])
        self.assertIn("same code each time", mail.outbox[0].body)
        self.past_cooldown()
        Client().post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                          "auth-password": "trail-mix-2026!"}, **IP)      # e.g. on their phone
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(code_in(mail.outbox[1]), first)
        self.token_step(first)                                      # the first email still works
        self.assertEqual(self.client.get("/members/").status_code, 200)

    def test_no_second_email_within_a_minute(self):
        accounts.approve(self.member)
        mail.outbox.clear()
        self.password_step()
        self.password_step()
        self.assertEqual(len(mail.outbox), 1)

    def test_used_code_is_not_sent_again(self):
        accounts.approve(self.member)
        self.password_step()
        used = code_in(mail.outbox[-1])
        self.token_step(used)
        self.client.logout()
        self.past_cooldown()
        mail.outbox.clear()
        self.password_step()
        self.assertNotEqual(code_in(mail.outbox[0]), used)

    def test_nearly_expired_code_is_replaced(self):
        accounts.approve(self.member)
        self.password_step()
        old = code_in(mail.outbox[-1])
        EmailDevice.objects.update(valid_until=timezone.now() + timedelta(minutes=30))
        self.past_cooldown()
        mail.outbox.clear()
        Client().post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                          "auth-password": "trail-mix-2026!"}, **IP)
        new = code_in(mail.outbox[0])
        self.assertNotEqual(new, old)
        self.assertEqual(EmailDevice.objects.get().token, new)
        self.assertGreater(EmailDevice.objects.get().valid_until, timezone.now() + timedelta(hours=23))

    def test_code_page_says_24_hours(self):
        accounts.approve(self.member)
        r = self.password_step()
        self.assertContains(r, "good for 24 hours")
        self.assertNotContains(r, "10 minutes")

    def test_sign_in_page_password_hint(self):
        r = self.client.get("/account/login/")
        self.assertContains(r, "Your gbnt.us password, not your park member portal password.")

    def test_remembered_device_skips_code(self):
        accounts.approve(self.member)
        self.password_step()
        self.token_step(code_in(mail.outbox[-1]), remember=True)
        cookie = next(c for k, c in self.client.cookies.items() if k.startswith("remember-cookie_"))
        self.client.logout()
        self.client.cookies[cookie.key] = cookie.value
        mail.outbox.clear()
        self.password_step()
        self.assertEqual(self.client.get("/members/").status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_wrong_emailed_code(self):
        accounts.approve(self.member)
        self.password_step()
        self.token_step("000000")
        self.assertNotEqual(self.client.get("/members/").status_code, 200)

    def test_sessions_last_90_days(self):
        accounts.approve(self.member)
        self.password_step()
        self.token_step(code_in(mail.outbox[-1]))
        s = Session.objects.get()
        self.assertGreater(s.expire_date, timezone.now() + timedelta(days=89))

    def test_suspend_signs_out_and_blocks(self):
        accounts.approve(self.member)
        self.password_step()
        self.token_step(code_in(mail.outbox[-1]))
        self.assertEqual(self.client.get("/members/").status_code, 200)
        accounts.suspend(self.member)
        self.assertNotEqual(self.client.get("/members/").status_code, 200)
        r = self.password_step()
        self.assertContains(r, "Contact us")

    def test_member_cannot_reach_admin_even_if_staff(self):
        accounts.approve(self.member)
        self.user.is_staff = self.user.is_superuser = True
        self.user.save()
        self.password_step()
        self.token_step(code_in(mail.outbox[-1]))
        self.assertEqual(self.client.get("/members/").status_code, 200)
        self.assertNotEqual(self.client.get("/admin/").status_code, 200)   # emailed code isn't enough

    def test_password_reset(self):
        accounts.approve(self.member)
        mail.outbox.clear()
        self.client.post("/account/password/reset/", {"email": "pat@example.com"})
        link = re.search(r"https?://\S+/account/password/reset/\S+/", mail.outbox[0].body).group(0)
        path = link.split("testserver", 1)[1]
        r = self.client.get(path, follow=True)
        self.client.post(r.redirect_chain[-1][0], {"new_password1": "new-trail-mix-27", "new_password2": "new-trail-mix-27"})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("new-trail-mix-27"))


@override_settings(STORAGES=STORAGES)
class StaffTests(TestCase):
    def test_staff_username_login_still_works_with_authenticator(self):
        user = get_user_model().objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        device = TOTPDevice.objects.create(user=user, name="default", confirmed=True)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                             "auth-password": "correct-horse-9"}, **IP)
        self.client.post("/account/login/", {"login_view-current_step": "token",
                                             "token-otp_token": str(totp(device.bin_key)).zfill(6)}, **IP)
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        self.assertEqual(self.client.get("/admin/core/member/").status_code, 200)

    def test_setup_page_offers_only_authenticator(self):
        get_user_model().objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                             "auth-password": "correct-horse-9"}, **IP)
        r = self.client.post("/account/two_factor/setup/", {"setup_view-current_step": "welcome"})
        self.assertContains(r, "QR code")           # straight to the authenticator step
        self.assertNotContains(r, "setup_view-method")  # no choice of method offered

    def test_admin_approve_action(self):
        admin_user = get_user_model().objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        device = TOTPDevice.objects.create(user=admin_user, name="default", confirmed=True)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                             "auth-password": "correct-horse-9"}, **IP)
        self.client.post("/account/login/", {"login_view-current_step": "token",
                                             "token-otp_token": str(totp(device.bin_key)).zfill(6)}, **IP)
        u = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "x", is_active=False)
        m = Member.objects.create(user=u, status=Member.Status.PENDING)
        Lot.objects.create(member=m, number="112")
        other = Member.objects.create(user=get_user_model().objects.create_user("sam@example.com", "sam@example.com", "x"),
                                      status=Member.Status.APPROVED)
        Lot.objects.create(member=other, number="112")
        r = self.client.get(f"/admin/core/member/{m.pk}/change/")
        self.assertContains(r, "112")              # shared-lot warning shows the other account
        self.client.post("/admin/core/member/", {"action": "approve_members", "_selected_action": [m.pk]})
        m.refresh_from_db()
        self.assertEqual(m.status, Member.Status.APPROVED)
        self.assertEqual(m.approved_by, admin_user)
