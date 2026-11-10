"""Roster check: matching rules, auto-approval, manual fallback, roster edits and lot-loss resets."""
import io
import re

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from core import accounts
from core.models import Lot, Member, NicknameGroup, RosterEntry
from core.roster import match_name, typo1

STORAGES = {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
IP = {"HTTP_X_FORWARDED_FOR": "203.0.113.40"}


def entry(lot, members, code=None):
    return RosterEntry.objects.create(lot=lot, membership=code or f"{lot}-XX", members=members)


class MatchingTests(TestCase):
    """Uses the nickname list loaded by the migration."""

    def level(self, first, last, members):
        return match_name(first, last, RosterEntry(lot="0001", membership="0001-X", members=members))[0]

    def test_exact_and_spouse(self):
        self.assertEqual(self.level("James", "Larkin", "James & Shelly Larkin"), "full")
        self.assertEqual(self.level("Shelly", "Larkin", "James & Shelly Larkin"), "full")

    def test_nicknames_and_short_forms(self):
        self.assertEqual(self.level("Mike", "McCready", "Kelly & Michael McCready & Selam"), "full")
        self.assertEqual(self.level("Bob", "Penner", "Robert Penner"), "full")
        self.assertEqual(self.level("Peggy", "Ostrow", "Margaret Ostrow"), "full")
        self.assertEqual(self.level("Chris", "Weatherby", "Christopher Weatherby"), "full")
        self.assertEqual(self.level("Christopher", "Dunleavy", "Chris Dunleavy"), "full")
        self.assertEqual(self.level("Todd", "Sorensen", "Herbert (Todd) & Kathleen Sorensen"), "full")

    def test_initials_and_trusts(self):
        self.assertEqual(self.level("Linda", "Whitcombe", "James & L. Whitcombe"), "full")
        self.assertEqual(self.level("Anyone", "McAvoy", "Family Trust McAvoy"), "full")
        self.assertEqual(self.level("Peggy", "Holloway", "Peggy Holloway Family Trust"), "full")

    def test_punctuation_and_multi_part_surnames(self):
        self.assertEqual(self.level("Lawrence", "OTierney", "Lawrence & Maeve O'Tierney"), "full")
        self.assertEqual(self.level("Tom", "Hartwell Pryce", "Tom & Ivy Hartwell-Pryce"), "full")
        self.assertEqual(self.level("Ivy", "Hartwell", "Tom & Ivy Hartwell-Pryce"), "full")
        self.assertEqual(self.level("Robert", "VanderKolk", "Robert Vander Kolk"), "full")
        self.assertEqual(self.level("Brett", "Delamonte", "Brett & Nadia DeLaMonte"), "full")
        self.assertEqual(self.level("Mark", "Markham", "Mark & Mary Markham"), "full")

    def test_typos(self):
        self.assertTrue(typo1("halvreson", "halverson"))
        self.assertEqual(self.level("Kevin", "Halversen", "Kevin & Sherri Halverson"), "full")
        self.assertEqual(self.level("Kevin", "Halvrson", "Kevin & Sherri Halverson"), "full")
        self.assertEqual(self.level("Shelley", "Larkin", "James & Shelly Larkin"), "full")
        self.assertEqual(self.level("Kevin", "Hlvrson", "Kevin & Sherri Halverson"), "none")   # two typos
        self.assertEqual(self.level("Oskar", "Pelle", "Oskar & Vera Pell"), "none")      # short names: exact only

    def test_surname_only_and_no_match(self):
        self.assertEqual(self.level("Tyler", "Larkin", "James & Shelly Larkin"), "surname")
        self.assertEqual(self.level("James", "Quimby", "James & Shelly Larkin"), "none")

    def test_nickname_added_in_admin_is_used(self):
        self.assertEqual(self.level("Buzz", "Aldrin", "Edwin Aldrin"), "surname")
        NicknameGroup.objects.create(names="Edwin, Buzz")
        self.assertEqual(self.level("Buzz", "Aldrin", "Edwin Aldrin"), "full")


@override_settings(STORAGES=STORAGES, MEMBER_SIGNUP_NOTIFY=["office@example.com"])
class SignupRosterTests(TestCase):
    def signup(self, first, last, lots, email="pat@example.com"):
        self.client.post("/account/signup/", {
            "first_name": first, "last_name": last, "email": email, "lots": lots,
            "password1": "trail-mix-2026!", "password2": "trail-mix-2026!", "website": ""}, **IP)
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        r = self.client.post("/account/signup/verify/", {"code": code}, follow=True)
        return r, Member.objects.get(user__email=email)

    def test_match_auto_approves_and_tells_office(self):
        entry("0086", "James & Shelly Larkin")
        r, m = self.signup("Jim", "Larkin", "86")
        self.assertContains(r, "Thanks, your email is confirmed")      # same page either way
        self.assertEqual(m.status, Member.Status.APPROVED)
        self.assertTrue(m.auto_approved and m.user.is_active)
        self.assertEqual(list(m.lots.values_list("number", flat=True)), ["0086"])
        office = [x for x in mail.outbox if x.to == ["office@example.com"]][-1]
        self.assertIn("Auto-approved", office.subject)
        self.assertIn("first name 'Jim' matched 'james'", office.body)
        self.assertIn(f"/admin/core/member/{m.pk}/change/", office.body)
        self.assertTrue(any(x.to == ["pat@example.com"] and "approved" in x.body for x in mail.outbox))

    def test_surname_only_goes_to_office_with_reason(self):
        entry("0086", "James & Shelly Larkin")
        _, m = self.signup("Tyler", "Larkin", "0086")
        self.assertEqual(m.status, Member.Status.PENDING)
        self.assertFalse(m.user.is_active)
        office = mail.outbox[-1]
        self.assertIn("waiting for approval", office.body)
        self.assertIn("first name 'Tyler' didn't match", office.body)

    def test_lot_not_on_roster(self):
        _, m = self.signup("James", "Larkin", "0999")
        self.assertEqual(m.status, Member.Status.PENDING)
        self.assertIn("lot isn't on the roster", m.match_note)

    def test_partial_match_approves_with_matched_lots_only(self):
        entry("0060", "Brett Kestrel", "0060-KB")
        entry("0066", "Rowan & Juno Tamarack", "0066-TR")
        entry("0067", "Rowan & Juno Tamarack", "0067-TR")
        _, m = self.signup("Juno", "Tamarack", "60, 66, 67")
        self.assertEqual(m.status, Member.Status.APPROVED)
        self.assertEqual(sorted(m.lots.values_list("number", flat=True)), ["0066", "0067"])
        office = [x for x in mail.outbox if x.to == ["office@example.com"]][-1]
        self.assertIn("Auto-approved", office.subject)
        self.assertIn("Not added to the account (didn't match)", office.body)
        self.assertIn('Lot 0060 ("Brett Kestrel", 0060-KB)', office.body)

    def test_no_lot_matching_keeps_all_lots_for_manual_review(self):
        entry("0086", "James & Shelly Larkin")
        entry("0087", "Robert Penner")
        _, m = self.signup("Tyler", "Quimby", "86, 87")
        self.assertEqual(m.status, Member.Status.PENDING)
        self.assertEqual(sorted(m.lots.values_list("number", flat=True)), ["0086", "0087"])
        self.assertIn("Lot 0087", m.match_note)

    def test_multiple_lots_all_matching(self):
        entry("0086", "James & Shelly Larkin")
        entry("0378", "James & Shelly Larkin", "0378-LJ")
        _, m = self.signup("Shelly", "Larkin", "86, 378")
        self.assertEqual(m.status, Member.Status.APPROVED)

    def test_cap_per_lot(self):
        entry("0086", "James & Shelly Larkin")
        for i in range(4):
            u = get_user_model().objects.create_user(f"s{i}@example.com", f"s{i}@example.com", "x")
            Lot.objects.create(member=Member.objects.create(user=u, status=Member.Status.APPROVED), number="0086")
        _, m = self.signup("James", "Larkin", "0086")
        self.assertEqual(m.status, Member.Status.PENDING)
        self.assertIn("already has 4 approved accounts", m.match_note)

    def test_cap_on_one_lot_still_approves_other_lot(self):
        entry("0086", "James & Shelly Larkin")
        entry("0378", "James & Shelly Larkin", "0378-LJ")
        for i in range(4):
            u = get_user_model().objects.create_user(f"s{i}@example.com", f"s{i}@example.com", "x")
            Lot.objects.create(member=Member.objects.create(user=u, status=Member.Status.APPROVED), number="0086")
        _, m = self.signup("James", "Larkin", "86, 378")
        self.assertEqual(m.status, Member.Status.APPROVED)
        self.assertEqual(list(m.lots.values_list("number", flat=True)), ["0378"])


@override_settings(STORAGES=STORAGES, MEMBER_SIGNUP_NOTIFY=["office@example.com"])
class RosterAdminTests(TestCase):
    def setUp(self):
        admin_user = get_user_model().objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        d = TOTPDevice.objects.create(user=admin_user, name="default", confirmed=True)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                             "auth-password": "correct-horse-9"}, **IP)
        self.client.post("/account/login/", {"login_view-current_step": "token",
                                             "token-otp_token": str(totp(d.bin_key)).zfill(6)}, **IP)
        self.e86 = entry("0086", "James & Shelly Larkin", "0086-LJ")
        self.e378 = entry("0378", "James & Shelly Larkin", "0378-LJ")

    def member(self, first, last, lots, auto=True, email=None):
        u = get_user_model().objects.create_user(email or f"{first.lower()}@example.com", email or f"{first.lower()}@example.com",
                                                 "x", first_name=first, last_name=last)
        m = Member.objects.create(user=u, status=Member.Status.APPROVED, auto_approved=auto)
        for n in lots:
            Lot.objects.create(member=m, number=n)
        return m

    def edit(self, e, members):
        return self.client.post(f"/admin/core/rosterentry/{e.pk}/change/", {
            "lot": e.lot, "membership": e.membership, "members": members, "date_purchased": "", "notes": ""}, follow=True)

    def test_roster_page_works(self):
        r = self.client.get("/admin/core/rosterentry/")
        self.assertContains(r, "James &amp; Shelly Larkin")

    def test_sale_of_only_lot_pauses_account(self):
        m = self.member("James", "Larkin", ["0086"])
        other_session = self.client_class()
        other_session.force_login(m.user)
        r = self.edit(self.e86, "Brett Kestrel")
        self.assertContains(r, "Pause account")
        self.client.post("/admin/core/rosterentry/review/?lots=0086", {"apply": [f"{m.pk}:0086"]})
        m.refresh_from_db(); m.user.refresh_from_db()
        self.assertEqual(m.status, Member.Status.PENDING)
        self.assertFalse(m.user.is_active)
        self.assertFalse(any(s.get_decoded().get("_auth_user_id") == str(m.user.pk) for s in Session.objects.all()))
        self.assertIn("paused", mail.outbox[-1].subject)
        self.assertIn("lot 0086 (their last lot)", m.match_note)

    def test_member_with_another_lot_keeps_access(self):
        m = self.member("James", "Larkin", ["0086", "0378"])
        r = self.edit(self.e86, "Brett Kestrel")
        self.assertContains(r, "Remove lot 0086; keeps 0378")
        self.client.post("/admin/core/rosterentry/review/?lots=0086", {"apply": [f"{m.pk}:0086"]})
        m.refresh_from_db()
        self.assertEqual(m.status, Member.Status.APPROVED)
        self.assertTrue(m.user.is_active)
        self.assertEqual(list(m.lots.values_list("number", flat=True)), ["0378"])

    def test_change_that_still_matches_affects_nobody(self):
        self.member("James", "Larkin", ["0086"])
        r = self.edit(self.e86, "James Larkin")
        self.assertContains(r, "No approved site account")

    def test_hand_approved_member_not_preticked_and_skip_changes_nothing(self):
        m = self.member("Tyler", "Larkin", ["0086"], auto=False)
        r = self.edit(self.e86, "Brett Kestrel")
        self.assertContains(r, f'value="{m.pk}:0086"')
        self.assertNotContains(r, f'value="{m.pk}:0086" checked')
        self.client.post("/admin/core/rosterentry/review/?lots=0086", {})
        m.refresh_from_db()
        self.assertEqual(m.status, Member.Status.APPROVED)

    def test_deleting_entry_reviews_lot(self):
        m = self.member("James", "Larkin", ["0086"])
        r = self.client.post(f"/admin/core/rosterentry/{self.e86.pk}/delete/", {"post": "yes"}, follow=True)
        self.assertContains(r, "Pause account")

    def test_staff_accounts_never_listed(self):
        m = self.member("Brad", "Staffer", ["0086"])
        m.user.is_staff = True; m.user.save()
        self.assertContains(self.edit(self.e86, "Brett Kestrel"), "No approved site account")

    def test_check_pending_against_roster_action(self):
        u = get_user_model().objects.create_user("jim@example.com", "jim@example.com", "x",
                                                 first_name="Jim", last_name="Larkin", is_active=False)
        m = Member.objects.create(user=u, status=Member.Status.PENDING)
        Lot.objects.create(member=m, number="0086")
        self.client.post("/admin/core/member/", {"action": "check_against_roster", "_selected_action": [m.pk]})
        m.refresh_from_db()
        self.assertEqual(m.status, Member.Status.APPROVED)


class ImportTests(TestCase):
    CSV = "lot,membership,members,date_purchased,active,check,source\n" \
          "0086,0086-LJ,James & Shelly Larkin,2025-03-14,yes,,p1\n" \
          "112,0112-AE,Eric Ambler,,yes,,p2\n"

    def run_import(self, text, *args):
        import sys
        out, old = io.StringIO(), sys.stdin
        sys.stdin = io.StringIO(text)
        try:
            call_command("import_roster", "-", *args, stdout=out)
        finally:
            sys.stdin = old
        return out.getvalue()

    def test_import_from_stdin(self):
        self.assertIn("2 added", self.run_import(self.CSV))
        e = RosterEntry.objects.get(membership="0112-AE")
        self.assertEqual(e.lot, "0112")
        self.assertEqual(str(RosterEntry.objects.get(membership="0086-LJ").date_purchased), "2025-03-14")
        self.assertIn("2 unchanged", self.run_import(self.CSV))

    def test_replace_removes_missing(self):
        self.run_import(self.CSV)
        out = self.run_import(self.CSV.splitlines()[0] + "\n" + self.CSV.splitlines()[1] + "\n", "--replace")
        self.assertIn("1 removed", out)
        self.assertEqual(RosterEntry.objects.count(), 1)


@override_settings(STORAGES=STORAGES, MEMBER_SIGNUP_NOTIFY=["office@example.com"])
class PlainTextEmailTests(TestCase):
    def test_names_not_html_escaped(self):
        u = get_user_model().objects.create_user("d@example.com", "d@example.com", "x",
                                                 first_name="Maeve", last_name="O'Tierney", is_active=False)
        m = Member.objects.create(user=u, status=Member.Status.PENDING)
        entry("0871", "Lawrence & Maeve O'Tierney")
        Lot.objects.create(member=m, number="0871")
        accounts.review_against_roster(m)
        office = [x for x in mail.outbox if x.to == ["office@example.com"]][-1]
        self.assertIn("Maeve O'Tierney", office.body)
        self.assertIn('"Lawrence & Maeve O\'Tierney"', office.body)
