"""Who gets an announcement, what the email looks like, and the sending itself.

Staff press Send -> queue() snapshots the recipients -> the mailer service (manage.py
send_announcements --loop) sends them, staying under DAILY_LIMIT per 24 hours (Brevo free plan:
300/day, shared with sign-in codes and signup emails)."""
import logging
import re
import smtplib
from datetime import timedelta
from html import unescape
from html.parser import HTMLParser

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from wagtail.rich_text import expand_db_html

from core.account_views import contact_email
from core.models import Member, split_lots
from core.site import site_name

from .models import Announcement, Recipient

logger = logging.getLogger(__name__)
UNSUB_SALT = "gbnt.announcements.unsubscribe"


def daily_limit():
    return getattr(settings, "ANNOUNCEMENT_DAILY_LIMIT", 250)


def sent_last_24h():
    return Recipient.objects.filter(status=Recipient.Status.SENT,
                                    sent_at__gte=timezone.now() - timedelta(hours=24)).count()


# --- Who ----------------------------------------------------------------------------------------
def audience(announcement):
    """Approved, active members who haven't unsubscribed (and, if set, have one of the lots)."""
    User = get_user_model()
    users = User.objects.filter(is_active=True, member__status=Member.Status.APPROVED,
                                member__announcements_opt_out=False).exclude(email="")
    lots = split_lots(announcement.lots)
    if lots:
        users = users.filter(member__lots__number__in=lots)
    return users.distinct().order_by("last_name", "first_name", "email")


def opted_out_count(announcement):
    User = get_user_model()
    users = User.objects.filter(is_active=True, member__status=Member.Status.APPROVED,
                                member__announcements_opt_out=True)
    lots = split_lots(announcement.lots)
    if lots:
        users = users.filter(member__lots__number__in=lots)
    return users.distinct().count()


@transaction.atomic
def queue(announcement, by):
    a = Announcement.objects.select_for_update().get(pk=announcement.pk)
    if a.status != Announcement.Status.DRAFT:
        return 0
    rows, seen = [], set()
    for u in audience(a):
        email = u.email.strip().lower()
        if email in seen:
            continue
        seen.add(email)
        rows.append(Recipient(announcement=a, user=u, name=u.get_full_name(), email=u.email))
    Recipient.objects.bulk_create(rows)
    a.status = Announcement.Status.SENDING if rows else Announcement.Status.SENT
    a.sent_by, a.send_started = by, timezone.now()
    if not rows:
        a.send_finished = a.send_started
    a.save()
    return len(rows)


# --- What ---------------------------------------------------------------------------------------
def unsubscribe_token(user):
    return signing.dumps(user.pk, salt=UNSUB_SALT, compress=True)


def user_for_token(token):
    try:
        pk = signing.loads(token, salt=UNSUB_SALT)
    except signing.BadSignature:
        return None
    return get_user_model().objects.filter(pk=pk).first()


def absolute(url):
    return url if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) else settings.SITE_URL + "/" + url.lstrip("/")


def body_html(announcement):
    html = expand_db_html(announcement.body)
    return re.sub(r'(href|src)="(/[^"]*)"', lambda m: f'{m.group(1)}="{absolute(m.group(2))}"', html)


class _Text(HTMLParser):
    """Plain-text copy of the formatted body: paragraphs, bullets, and links written out."""
    BLOCKS = {"p", "h2", "h3", "h4", "ul", "ol", "div", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.href, self.link_text, self.lists = [], None, "", []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKS:
            self.out.append("\n\n")
        if tag in ("ul", "ol"):
            self.lists.append([tag, 0])
        elif tag == "li" and self.lists:
            self.lists[-1][1] += 1
            kind, n = self.lists[-1]
            self.out.append("\n" + "   " * (len(self.lists) - 1) + (f"{n}. " if kind == "ol" else "- "))
        elif tag == "br":
            self.out.append("\n")
        elif tag == "hr":
            self.out.append("\n\n----------\n\n")
        elif tag == "a":
            self.href, self.link_text = dict(attrs).get("href"), ""

    def handle_endtag(self, tag):
        if tag in ("ul", "ol") and self.lists:
            self.lists.pop()
            self.out.append("\n\n")
        elif tag in self.BLOCKS:
            self.out.append("\n\n")
        elif tag == "a" and self.href:
            if self.href.rstrip("/") != self.link_text.strip().rstrip("/") and not self.href.startswith("mailto:"):
                self.out.append(f" ({self.href})")
            self.href = None

    def handle_data(self, data):
        data = re.sub(r"\s+", " ", data)
        if self.href is not None:
            self.link_text += data
        self.out.append(data)


def body_text(html):
    p = _Text()
    p.feed(html)
    text = "".join(p.out)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+(?=[^-\d ])", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", unescape(text)).strip()


def build_message(announcement, user, email, test=False, connection=None):
    unsub = settings.SITE_URL + reverse("announcements_unsubscribe", args=[unsubscribe_token(user)])
    html_body = body_html(announcement)
    ctx = {"site_name": site_name(), "subject": announcement.subject, "body_html": html_body,
           "body_text": body_text(html_body), "unsubscribe_url": unsub, "test": test,
           "account_url": settings.SITE_URL + reverse("my_account"), "contact": contact_email()}
    subject = ("[Test] " if test else "") + announcement.subject
    msg = EmailMultiAlternatives(
        subject, render_to_string("announcements/email.txt", ctx), settings.DEFAULT_FROM_EMAIL, [email],
        reply_to=[contact_email()], connection=connection,
        headers={"List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
                 "List-Id": f"{site_name()} announcements <announcements.{_domain()}>"})
    msg.attach_alternative(render_to_string("announcements/email.html", ctx), "text/html")
    return msg


def _domain():
    from core.site import site_domain
    return site_domain()


def send_test(announcement, user):
    build_message(announcement, user, user.email, test=True).send()


# --- Sending ------------------------------------------------------------------------------------
def send_waiting(max_batch=50):
    """Send waiting copies, oldest announcement first, within today's allowance.
    Returns the number sent. Safe to run from more than one process."""
    allowance = daily_limit() - sent_last_24h()
    sent = 0
    if allowance > 0:
        with transaction.atomic():
            # of=("self",): lock only the copies; Postgres can't lock the optional user/member rows
            batch = list(Recipient.objects.select_for_update(skip_locked=True, of=("self",))
                         .filter(status=Recipient.Status.WAITING)
                         .select_related("announcement", "user", "user__member")
                         .order_by("announcement__send_started", "id")[:min(allowance, max_batch)])
            connection = get_connection() if batch else None
            try:
                for r in batch:
                    member = getattr(r.user, "member", None) if r.user else None
                    if not (r.user and r.user.is_active and member and member.status == Member.Status.APPROVED):
                        r.status, r.note = Recipient.Status.SKIPPED, "No longer an approved member"
                    elif member.announcements_opt_out:
                        r.status, r.note = Recipient.Status.SKIPPED, "Unsubscribed before it was sent"
                    else:
                        try:
                            build_message(r.announcement, r.user, r.email, connection=connection).send()
                            r.status, r.sent_at, r.note = Recipient.Status.SENT, timezone.now(), ""
                            sent += 1
                        except smtplib.SMTPRecipientsRefused as e:  # this address only; the rest still go
                            r.status, r.note = Recipient.Status.FAILED, _reason(e)
                        except Exception as e:
                            # Mail server unreachable, login refused, etc.: leave this and the rest
                            # waiting and try again on the next round
                            r.note = f"Will retry: {_reason(e)}"
                            r.save(update_fields=["note"])
                            logger.warning("Announcement sending paused: %s", e)
                            break
                    r.save(update_fields=["status", "sent_at", "note"])
            finally:
                if connection is not None:
                    connection.close()
    finish_done()
    return sent


def _reason(e):
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        code, msg = next(iter(e.recipients.values()), (0, b""))
        msg = msg.decode(errors="replace") if isinstance(msg, bytes) else str(msg)
        return f"Refused by mail server: {code} {msg}"[:300]
    return (str(e) or e.__class__.__name__)[:300]


def finish_done():
    for a in Announcement.objects.filter(status=Announcement.Status.SENDING):
        if not a.recipients.filter(status=Recipient.Status.WAITING).exists():
            a.status, a.send_finished = Announcement.Status.SENT, timezone.now()
            a.save(update_fields=["status", "send_finished"])


def retry_failed(announcement):
    n = announcement.recipients.filter(status=Recipient.Status.FAILED).update(status=Recipient.Status.WAITING, note="")
    if n:
        announcement.status, announcement.send_finished = Announcement.Status.SENDING, None
        announcement.save(update_fields=["status", "send_finished"])
    return n


# --- Opting out -----------------------------------------------------------------------------------
def set_opt_out(user, opt_out):
    member = getattr(user, "member", None)
    if member is None:
        return False
    member.announcements_opt_out = opt_out
    member.announcements_opt_out_at = timezone.now() if opt_out else None
    member.save(update_fields=["announcements_opt_out", "announcements_opt_out_at"])
    return True
