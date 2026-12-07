import re

from django.conf import settings
from django.db import models
from django.utils import timezone

LOT_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,9}$")


_LOT_WORDS = re.compile(r"\b(?:LOTS?|SITES?|NOS?|NUMBERS?|AND|ALSO|PLUS)\b|#")
_LOT_SPLIT = re.compile(r"[^A-Z0-9-]+")


def split_lots(text):
    """Pull lot numbers out of whatever a member typed: '1099, 926', '1099 and 926', '1099AND926',
    'Lots #1099 & #926', '1099/926', '1099-926', '1099 926'. Returns normalized lots, no repeats."""
    t = (text or "").upper()
    t = re.sub(r"(?<=\d)(AND|&|\+)(?=\d)", " ", t)            # 1099AND926, 1099&926
    t = re.sub(r"(?<=\d)(AND)\b|\b(AND)(?=\d)", " ", t)       # 1099AND 926, 1099 AND926
    t = _LOT_WORDS.sub(" ", t)
    out = []
    for token in _LOT_SPLIT.split(t):
        token = token.strip("-")
        if not token:
            continue
        parts = token.split("-") if re.fullmatch(r"\d+(?:-\d+)+", token) else [token]   # 1099-926 -> two lots
        for part in parts:
            lot = normalize_lot(part)
            if lot and lot not in out:
                out.append(lot)
    return out


def normalize_lot(value):
    """'112', '0112' and ' 112 ' are the same lot: plain numbers are padded to 4 digits like MAAS."""
    v = value.strip().upper().replace(" ", "")
    return v.zfill(4) if v.isdigit() else v


class Member(models.Model):
    """A site account belonging to a GBNT member (staff accounts don't need one)."""

    class Status(models.TextChoices):
        UNVERIFIED = "unverified", "Email not confirmed"
        PENDING = "pending", "Awaiting approval"
        APPROVED = "approved", "Approved"
        SUSPENDED = "suspended", "Suspended"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="member")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.UNVERIFIED)
    phone = models.CharField(max_length=20, blank=True, help_text="For text sign-in codes (not used yet).")
    announcements_opt_out = models.BooleanField(
        "No announcement emails", default=False,
        help_text="Set when the member unsubscribes. Sign-in codes and password resets still go out.")
    announcements_opt_out_at = models.DateTimeField("Unsubscribed", null=True, blank=True)
    signup_ip = models.GenericIPAddressField(null=True, blank=True)
    created = models.DateTimeField(default=timezone.now)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")
    auto_approved = models.BooleanField(default=False, help_text="Approved automatically by the roster check.")
    match_note = models.TextField("Roster check", blank=True,
                                  help_text="Why the roster check approved this account, or why it didn't.")

    # One-time code that confirms the email address at signup (stored hashed)
    email_code_hash = models.CharField(max_length=64, blank=True)
    email_code_sent_at = models.DateTimeField(null=True, blank=True)
    email_code_attempts = models.PositiveSmallIntegerField(default=0)
    # Earlier codes that still work: [[hash, sent_at ISO time], ...]. See accounts.send_code.
    earlier_codes = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return self.user.get_full_name() or self.user.email

    @property
    def lot_list(self):
        return ", ".join(self.lots.values_list("number", flat=True))


class Lot(models.Model):
    """A campsite lot number a member claims. Several accounts may share a lot (e.g. a household)."""

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="lots")
    number = models.CharField(max_length=10)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["member", "number"], name="unique_lot_per_member")]

    def __str__(self):
        return self.number

    def save(self, *args, **kwargs):
        self.number = normalize_lot(self.number)   # 174 -> 0174, however it was entered
        super().save(*args, **kwargs)


class RosterEntry(models.Model):
    """One membership from the MAAS master list: who holds which lot. Edited in Admin -> Roster."""
    lot = models.CharField(max_length=10, db_index=True, help_text="4-digit site number, e.g. 0112")
    membership = models.CharField(max_length=20, unique=True, help_text="MAAS membership code, e.g. 0112-AE")
    members = models.CharField(max_length=200, help_text="Names as MAAS lists them, e.g. James & Shelly Larkin")
    date_purchased = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["lot", "membership"]
        verbose_name = "roster entry"
        verbose_name_plural = "roster"

    def __str__(self):
        return f"{self.lot} {self.members}"

    def save(self, *args, **kwargs):
        self.lot = normalize_lot(self.lot)
        super().save(*args, **kwargs)


class NicknameGroup(models.Model):
    """Names that count as the same first name for the roster check, e.g. Michael, Mike, Mikey."""
    names = models.CharField(max_length=300, help_text="Comma-separated, e.g. Michael, Mike, Mikey, Mick")

    class Meta:
        ordering = ["names"]
        verbose_name = "nickname group"

    def __str__(self):
        return self.names

    def name_set(self):
        return {n.strip().lower() for n in self.names.split(",") if n.strip()}
