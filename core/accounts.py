"""Member signup, email confirmation, approval and suspension."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone
from django.template.loader import render_to_string
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.dateparse import parse_datetime
from django_otp.plugins.otp_email.models import EmailDevice

from . import emails
from .site import site_name
from .models import Lot, Member

CODE_TTL = timedelta(hours=24)
CODE_MAX_ATTEMPTS = 5            # wrong tries, counted across all of a member's live signup codes
CODES_KEPT = 5                   # signup codes that work at once (the newest and up to 4 earlier ones)
RESEND_COOLDOWN = timedelta(seconds=60)
LOGIN_CODE_MIN_LEFT = timedelta(hours=1)   # re-send a sign-in code only if it has this long left
SIGNUPS_PER_IP_PER_HOUR = 5


def _hash(code):
    return salted_hmac("gbnt.signup-code", code).hexdigest()


def signup_rate_limited(ip):
    since = timezone.now() - timedelta(hours=1)
    return Member.objects.filter(signup_ip=ip, created__gte=since).count() >= SIGNUPS_PER_IP_PER_HOUR


def email_in_use(email):
    User = get_user_model()
    return User.objects.filter(email__iexact=email).exclude(member__status=Member.Status.UNVERIFIED).exists() \
        or User.objects.filter(username__iexact=email).exclude(member__status=Member.Status.UNVERIFIED).exists()


@transaction.atomic
def create_member(data, ip):
    """Create an inactive, unconfirmed account and email it a code. Replaces an
    earlier unconfirmed signup for the same address, so nobody can squat an email."""
    User = get_user_model()
    User.objects.filter(email__iexact=data["email"], member__status=Member.Status.UNVERIFIED).delete()
    user = User(username=data["email"], email=data["email"], first_name=data["first_name"].strip(),
                last_name=data["last_name"].strip(), is_active=False)
    user.set_password(data["password1"])
    user.save()
    member = Member.objects.create(user=user, signup_ip=ip)
    Lot.objects.bulk_create([Lot(member=member, number=n) for n in data["lots"]])
    send_code(member)
    return member


def _live(sent_at, now):
    return sent_at is not None and now - sent_at <= CODE_TTL


def _earlier_codes(member, now):
    """Earlier signup codes that still work: [(hash, sent_at), ...], oldest first."""
    codes = []
    for h, sent in member.earlier_codes or []:
        sent_at = parse_datetime(sent)
        if h and _live(sent_at, now):
            codes.append((h, sent_at))
    return codes


def send_code(member):
    """Email a new signup code. Codes sent earlier keep working until they expire (up to
    CODES_KEPT at once), so a member who asked twice can use either email. After too many
    wrong tries the slate is wiped: the old codes stop working and the count starts again."""
    now = timezone.now()
    kept = []
    if member.email_code_attempts >= CODE_MAX_ATTEMPTS:
        member.email_code_attempts = 0
    else:
        kept = _earlier_codes(member, now)
        if member.email_code_hash and _live(member.email_code_sent_at, now):
            kept.append((member.email_code_hash, member.email_code_sent_at))
        kept = kept[-(CODES_KEPT - 1):]
    code = f"{secrets.randbelow(10**6):06d}"
    member.earlier_codes = [[h, sent_at.isoformat()] for h, sent_at in kept]
    member.email_code_hash = _hash(code)
    member.email_code_sent_at = now
    member.save(update_fields=["email_code_hash", "email_code_sent_at", "email_code_attempts", "earlier_codes"])
    emails.send(member.user.email, "signup_code", {"code": code, "member": member},
                f"Your {site_name()} confirmation code")


def can_resend(member):
    return not member.email_code_sent_at or timezone.now() - member.email_code_sent_at >= RESEND_COOLDOWN


def check_code(member, code):
    """Returns 'ok', 'wrong', 'expired' or 'locked'."""
    now = timezone.now()
    live = [h for h, _ in _earlier_codes(member, now)]
    if member.email_code_hash and _live(member.email_code_sent_at, now):
        live.append(member.email_code_hash)
    if member.email_code_attempts >= CODE_MAX_ATTEMPTS:
        return "locked"
    if not live:
        return "expired"
    typed = _hash(code.strip())
    if any([constant_time_compare(typed, h) for h in live]):     # list: compare against every code
        member.status = Member.Status.PENDING
        member.email_code_hash = ""
        member.earlier_codes = []
        member.save(update_fields=["status", "email_code_hash", "earlier_codes"])
        review_against_roster(member)
        return "ok"
    member.email_code_attempts += 1
    member.save(update_fields=["email_code_attempts"])
    return "locked" if member.email_code_attempts >= CODE_MAX_ATTEMPTS else "wrong"


def send_login_code(device):
    """Email the sign-in code for a new device. If the member's last code is still good (with at
    least LOGIN_CODE_MIN_LEFT to go), send that same code again instead of making a new one, so
    every email they've had works. django-otp's cooldown between emails still applies."""
    if not isinstance(device, EmailDevice):
        device.generate_challenge()              # authenticator apps: nothing is sent
        return
    if not device.token or device.valid_until - timezone.now() < LOGIN_CODE_MIN_LEFT:
        device.generate_challenge()              # new code (django-otp's own delivery)
        return
    allowed, _ = device.generate_is_allowed()
    if not allowed:
        return                                   # emailed a moment ago
    device.cooldown_set(commit=True)
    device.send_mail(render_to_string(settings.OTP_EMAIL_BODY_TEMPLATE_PATH, {"token": device.token}))


def review_against_roster(member):
    """Approve automatically if the roster matches; otherwise leave it for a person, with the reason."""
    from .roster import check_member
    ok, note, matched_lots = check_member(member)
    member.match_note = note
    member.save(update_fields=["match_note"])
    if ok:
        member.lots.exclude(number__in=matched_lots).delete()   # keep only the lots that matched
        approve(member, by=None, auto=True)
        if settings.MEMBER_SIGNUP_NOTIFY:
            emails.send(settings.MEMBER_SIGNUP_NOTIFY, "staff_auto_approved", {"member": member},
                        f"Auto-approved {site_name()} member: {member}")
    else:
        notify_staff_of_signup(member)
    return ok


def notify_staff_of_signup(member):
    if settings.MEMBER_SIGNUP_NOTIFY:
        emails.send(settings.MEMBER_SIGNUP_NOTIFY, "staff_new_signup", {"member": member},
                    f"New {site_name()} member signup: {member}")


def notify_existing_account(email):
    emails.send(email, "already_registered", {"email": email}, f"About your {site_name()} signup")


@transaction.atomic
def approve(member, by=None, auto=False):
    user = member.user
    user.is_active = True
    user.save(update_fields=["is_active"])
    member.status = Member.Status.APPROVED
    member.approved_at = timezone.now()
    member.approved_by = by
    member.auto_approved = auto
    member.save(update_fields=["status", "approved_at", "approved_by", "auto_approved"])
    user.groups.add(Group.objects.get_or_create(name="Members")[0])  # for group-only pages later
    # New-device check for members: a code emailed to them
    if not EmailDevice.objects.filter(user=user).exists():
        EmailDevice.objects.create(user=user, name="default", confirmed=True)
    emails.send(user.email, "approved", {"member": member}, f"Your {site_name()} account is ready")


def end_sessions(user):
    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if str(s.get_decoded().get("_auth_user_id")) == str(user.pk):
            s.delete()


@transaction.atomic
def suspend(member):
    member.user.is_active = False
    member.user.save(update_fields=["is_active"])
    member.status = Member.Status.SUSPENDED
    member.save(update_fields=["status"])
    end_sessions(member.user)


def remove_lot(member, lot, by=None):
    """A roster change took this lot away from the member. If it was their last lot, pause the
    account: inactive, signed out everywhere, back to awaiting approval, and emailed."""
    from django.utils import timezone as tz
    remaining = member.lots.exclude(number=lot)
    stamp = tz.localtime().strftime("%Y-%m-%d")
    if remaining.exists():
        member.lots.filter(number=lot).delete()
        member.match_note = (f"{stamp}: lot {lot} removed after a roster change.\n" + member.match_note).strip()
        member.save(update_fields=["match_note"])
        return "lot_removed"
    user = member.user
    user.is_active = False
    user.save(update_fields=["is_active"])
    user.groups.remove(*user.groups.filter(name="Members"))
    member.status = Member.Status.PENDING
    member.auto_approved = False
    member.match_note = (f"{stamp}: account paused: lot {lot} (their last lot) changed on the roster.\n"
                         + member.match_note).strip()
    member.save(update_fields=["status", "auto_approved", "match_note"])
    end_sessions(user)
    emails.send(user.email, "account_paused", {"member": member, "lot": lot},
                f"Your {site_name()} account is paused")
    return "paused"
