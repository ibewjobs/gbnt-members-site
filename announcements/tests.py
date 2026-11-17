import re
import smtplib
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from core import accounts
from core.models import Lot, Member

from . import sending
from .models import Announcement, Recipient

STORAGES = {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
IP = {"HTTP_X_FORWARDED_FOR": "203.0.113.70"}
User = get_user_model()


def member(email, first, last, lots=("112",), status="approved"):
    u = User.objects.create_user(email, email, "trail-mix-2026!", first_name=first, last_name=last, is_active=False)
    m = Member.objects.create(user=u, status=Member.Status.PENDING)
    for n in lots:
        Lot.objects.create(member=m, number=n)
    if status == "approved":
        accounts.approve(m)
    return u


def totp_login(client, username, password):
    u = User.objects.get(username=username)
    d = TOTPDevice.objects.create(user=u, name="default", confirmed=True)
    client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": username,
                                    "auth-password": password}, **IP)
    client.post("/account/login/", {"login_view-current_step": "token",
                                    "token-otp_token": str(totp(d.bin_key)).zfill(6)}, **IP)


BODY = ('<h2>Water shut-off</h2><p>The <b>water</b> is off Saturday. See <a href="https://example.org/map">the map</a>.</p>'
        '<ul><li>Fill jugs</li><li>Close taps</li></ul>')


@override_settings(STORAGES=STORAGES, SITE_URL="https://gbnt.us", DEFAULT_FROM_ADDRESS="noreply@gbnt.us",
                   CONTACT_EMAIL="info@gbnt.us", ANNOUNCEMENT_DAILY_LIMIT=250)
class AnnouncementTests(TestCase):
    def setUp(self):
        self.pat = member("pat@example.com", "Pat", "Camper", ["112"])
        self.lee = member("lee@example.com", "Lee", "Hiker", ["1099", "0926"])
        self.sam = member("sam@example.com", "Sam", "Pending", ["0200"], status="pending")
        self.out = member("out@example.com", "Opted", "Out", ["0300"])
        self.out.member.announcements_opt_out = True
        self.out.member.save()
        self.staff = User.objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        mail.outbox.clear()

    def draft(self, **kw):
        return Announcement.objects.create(subject=kw.pop("subject", "Water shut-off Saturday"),
                                           body=kw.pop("body", BODY), created_by=self.staff, **kw)

    # --- who gets it ---
    def test_audience_is_approved_subscribed_members(self):
        a = self.draft()
        self.assertEqual([u.email for u in sending.audience(a)], ["pat@example.com", "lee@example.com"])
        self.assertEqual(sending.opted_out_count(a), 1)
        a.lots = "1099, 926"
        self.assertEqual([u.email for u in sending.audience(a)], ["lee@example.com"])

    # --- the email ---
    def test_email_has_unsubscribe_headers_reply_to_and_text_copy(self):
        a = self.draft()
        sending.queue(a, self.staff)
        sending.send_waiting()
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["lee@example.com", "pat@example.com"])
        m = next(m for m in mail.outbox if m.to == ["pat@example.com"])
        self.assertEqual(m.subject, "Water shut-off Saturday")
        self.assertEqual(m.reply_to, ["info@gbnt.us"])
        self.assertEqual(m.extra_headers["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")
        self.assertRegex(m.extra_headers["List-Unsubscribe"], r"^<https://gbnt\.us/announcements/unsubscribe/[^/]+/>$")
        self.assertIn("Water shut-off", m.body)
        self.assertIn("- Fill jugs", m.body)
        self.assertIn("the map (https://example.org/map)", m.body)
        self.assertIn("Unsubscribe from announcements: https://gbnt.us/announcements/unsubscribe/", m.body)
        html = m.alternatives[0][0]
        self.assertIn("<b>water</b>", html)
        self.assertIn("Unsubscribe</a>", html)

    def test_page_links_become_full_addresses(self):
        from pages.models import NewsIndexPage
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        a = self.draft(body=f'<p>Read <a linktype="page" id="{news.pk}">the news</a>.</p>')
        self.assertIn('href="https://gbnt.us/news/"', sending.body_html(a))

    def test_send_records_each_copy_and_finishes(self):
        a = self.draft()
        self.assertEqual(sending.queue(a, self.staff), 2)
        a.refresh_from_db()
        self.assertEqual(a.status, "sending")
        call_command("send_announcements")
        a.refresh_from_db()
        self.assertEqual(a.status, "sent")
        self.assertEqual(a.counts()["sent"], 2)
        self.assertTrue(all(r.sent_at for r in a.recipients.all()))
        self.assertEqual(sending.queue(a, self.staff), 0)      # can't be sent twice
        self.assertEqual(Recipient.objects.count(), 2)

    def test_daily_limit_holds_the_rest(self):
        a = self.draft()
        sending.queue(a, self.staff)
        with self.settings(ANNOUNCEMENT_DAILY_LIMIT=1):
            sending.send_waiting()
            self.assertEqual(len(mail.outbox), 1)
            sending.send_waiting()
            self.assertEqual(len(mail.outbox), 1)                # nothing more today
        a.refresh_from_db()
        self.assertEqual(a.status, "sending")
        Recipient.objects.filter(status="sent").update(sent_at="2020-01-01T00:00Z")   # a day later
        sending.send_waiting()
        self.assertEqual(len(mail.outbox), 2)
        a.refresh_from_db()
        self.assertEqual(a.status, "sent")

    def test_unsubscribed_after_queueing_is_skipped(self):
        a = self.draft()
        sending.queue(a, self.staff)
        sending.set_opt_out(self.lee, True)
        sending.send_waiting()
        self.assertEqual([m.to for m in mail.outbox], [["pat@example.com"]])
        self.assertEqual(a.recipients.get(email="lee@example.com").status, "skipped")

    def test_refused_address_fails_but_others_send(self):
        a = self.draft()
        sending.queue(a, self.staff)
        real = mail.EmailMultiAlternatives.send

        def fake(msg, *args, **kw):
            if msg.to == ["lee@example.com"]:
                raise smtplib.SMTPRecipientsRefused({"lee@example.com": (550, b"No such user")})
            return real(msg, *args, **kw)
        with mock.patch.object(mail.EmailMultiAlternatives, "send", fake):
            sending.send_waiting()
        r = a.recipients.get(email="lee@example.com")
        self.assertEqual(r.status, "failed")
        self.assertIn("550 No such user", r.note)
        self.assertEqual(a.recipients.get(email="pat@example.com").status, "sent")
        self.assertEqual(sending.retry_failed(a), 1)
        sending.send_waiting()
        self.assertEqual(a.recipients.get(email="lee@example.com").status, "sent")

    def test_mail_server_down_leaves_copies_waiting(self):
        a = self.draft()
        sending.queue(a, self.staff)
        with mock.patch.object(mail.EmailMultiAlternatives, "send", side_effect=ConnectionRefusedError("down")):
            sending.send_waiting()
        self.assertEqual(a.recipients.filter(status="waiting").count(), 2)
        self.assertIn("Will retry", a.recipients.filter(note__startswith="Will retry").get().note)
        sending.send_waiting()
        self.assertEqual(a.recipients.filter(status="sent").count(), 2)

    # --- opting out ---
    def test_unsubscribe_link_asks_then_unsubscribes_and_can_undo(self):
        url = "/announcements/unsubscribe/%s/" % sending.unsubscribe_token(self.pat)
        c = Client()
        r = c.get(url)
        self.assertContains(r, "Unsubscribe from announcements?")
        self.pat.member.refresh_from_db()
        self.assertFalse(self.pat.member.announcements_opt_out)      # a link preview doesn't unsubscribe
        r = c.post(url, {"action": "unsubscribe"})
        self.assertContains(r, "unsubscribed")
        self.pat.member.refresh_from_db()
        self.assertTrue(self.pat.member.announcements_opt_out)
        self.assertIsNotNone(self.pat.member.announcements_opt_out_at)
        c.post(url, {"action": "resubscribe"})
        self.pat.member.refresh_from_db()
        self.assertFalse(self.pat.member.announcements_opt_out)

    def test_one_click_unsubscribe_from_mail_app(self):
        url = "/announcements/unsubscribe/%s/" % sending.unsubscribe_token(self.pat)
        r = Client(enforce_csrf_checks=True).post(url, "List-Unsubscribe=One-Click",
                                                  content_type="application/x-www-form-urlencoded")
        self.assertEqual(r.status_code, 200)
        self.pat.member.refresh_from_db()
        self.assertTrue(self.pat.member.announcements_opt_out)

    def test_bad_token(self):
        r = Client().get("/announcements/unsubscribe/not-a-real-token/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "Link not recognized", status_code=404)

    def test_my_account_setting(self):
        c = Client()
        c.force_login(self.pat)
        self.assertContains(c.get("/account/"), 'name="announcements" checked')
        c.post("/account/announcements/", {})
        self.pat.member.refresh_from_db()
        self.assertTrue(self.pat.member.announcements_opt_out)
        r = c.get("/account/")
        self.assertContains(r, "Announcement emails are turned off")
        self.assertNotContains(r, 'name="announcements" checked')
        c.post("/account/announcements/", {"announcements": "on"})
        self.pat.member.refresh_from_db()
        self.assertFalse(self.pat.member.announcements_opt_out)

    # --- staff pages ---
    def test_staff_write_test_and_send(self):
        totp_login(self.client, "gbntadmin", "correct-horse-9")
        r = self.client.get("/cms/")
        self.assertContains(r, "/cms/announcements/")
        self.assertEqual(self.client.get("/cms/announcements/new/").status_code, 200)
        r = self.client.post("/cms/announcements/new/", {
            "subject": "Road grading", "lots": "1099AND926",
            "body": '{"blocks":[{"key":"a","type":"unstyled","text":"Grading Monday.","depth":0,'
                    '"inlineStyleRanges":[],"entityRanges":[]}],"entityMap":{}}'})
        a = Announcement.objects.get()
        self.assertRedirects(r, f"/cms/announcements/{a.pk}/")
        self.assertEqual(a.lots, "1099, 0926")
        self.assertIn("Grading Monday.", a.body)
        r = self.client.get(f"/cms/announcements/{a.pk}/")
        self.assertContains(r, "Send to 1 member")
        self.assertContains(r, "Replies go to info@gbnt.us")
        self.assertContains(r, 'srcdoc="&lt;!DOCTYPE html&gt;')
        self.assertContains(r, "lee@example.com")
        self.client.post(f"/cms/announcements/{a.pk}/test/")
        self.assertEqual(mail.outbox[-1].to, ["steve@example.com"])
        self.assertTrue(mail.outbox[-1].subject.startswith("[Test] "))
        # needs the confirm box
        self.client.post(f"/cms/announcements/{a.pk}/send/", {"count": "1"})
        self.assertFalse(Recipient.objects.exists())
        self.client.post(f"/cms/announcements/{a.pk}/send/", {"count": "1", "confirm": "on"})
        self.assertEqual(Recipient.objects.get().email, "lee@example.com")
        # no edits once sent
        r = self.client.get(f"/cms/announcements/{a.pk}/edit/")
        self.assertRedirects(r, f"/cms/announcements/{a.pk}/", fetch_redirect_response=False)
        sending.send_waiting()
        r = self.client.get(f"/cms/announcements/{a.pk}/")
        self.assertContains(r, "Sent 1 of 1")
        self.assertContains(self.client.get("/cms/announcements/"), "1 of 1")

    def test_count_mismatch_refuses_send(self):
        totp_login(self.client, "gbntadmin", "correct-horse-9")
        a = self.draft()
        self.client.post(f"/cms/announcements/{a.pk}/send/", {"count": "5", "confirm": "on"})
        self.assertFalse(Recipient.objects.exists())

    def test_editors_and_members_cannot_use_it(self):
        editor = User.objects.create_user("ed@example.com", "ed@example.com", "editor-pass-27!")
        editor.user_permissions.add(Permission.objects.get(codename="access_admin"))
        for g in Group.objects.filter(name__in=["Editors", "Moderators"]):
            editor.groups.add(g)
        totp_login(self.client, "ed@example.com", "editor-pass-27!")
        self.assertEqual(self.client.get("/cms/").status_code, 200)
        self.assertNotContains(self.client.get("/cms/"), "/cms/announcements/")
        r = self.client.get("/cms/announcements/")
        self.assertEqual((r.status_code, r["Location"]), (302, "/cms/"))     # Wagtail: "no permission" message
        a = self.draft()
        self.client.post(f"/cms/announcements/{a.pk}/send/", {"count": "2", "confirm": "on"})
        self.assertFalse(Recipient.objects.exists())
        c = Client()
        c.force_login(self.pat)
        self.assertNotEqual(c.get("/cms/announcements/").status_code, 200)
