import re

from django.conf import settings
from django.db import models
from django.utils import timezone

LOT_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,9}$")


def normalize_lot(value):
    return value.strip().upper().replace(" ", "")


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
    signup_ip = models.GenericIPAddressField(null=True, blank=True)
    created = models.DateTimeField(default=timezone.now)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")

    # One-time code that confirms the email address at signup (stored hashed)
    email_code_hash = models.CharField(max_length=64, blank=True)
    email_code_sent_at = models.DateTimeField(null=True, blank=True)
    email_code_attempts = models.PositiveSmallIntegerField(default=0)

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
