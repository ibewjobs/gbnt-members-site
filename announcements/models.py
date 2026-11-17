"""Announcement emails to members, written and sent by staff in the editor (/cms/announcements/)."""
from django.conf import settings
from django.db import models
from wagtail.fields import RichTextField

BODY_FEATURES = ["h2", "h3", "bold", "italic", "ol", "ul", "link", "hr"]


class Announcement(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENDING = "sending", "Sending"
        SENT = "sent", "Sent"

    subject = models.CharField(max_length=200)
    body = RichTextField(features=BODY_FEATURES)
    lots = models.CharField(
        "Only these lots", max_length=500, blank=True,
        help_text="Leave blank to send to all approved members. Or list lots, separated by commas: 1099, 926")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    send_started = models.DateTimeField(null=True, blank=True)
    send_finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return self.subject

    def counts(self):
        c = {s: 0 for s in Recipient.Status.values}
        for row in self.recipients.values("status").annotate(n=models.Count("id")):
            c[row["status"]] = row["n"]
        c["total"] = sum(c.values())
        return c


class Recipient(models.Model):
    """One member's copy of an announcement. Created when staff press Send; the mailer works through them."""
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    announcement = models.ForeignKey(Announcement, on_delete=models.CASCADE, related_name="recipients")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="+")
    name = models.CharField(max_length=300, blank=True)
    email = models.EmailField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WAITING, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True, db_index=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["name", "email"]
        constraints = [models.UniqueConstraint(fields=["announcement", "email"], name="one_copy_per_address")]
