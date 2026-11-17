"""Staff pages in the editor: write an announcement, send a test, send to members, see who got it."""
from functools import wraps

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from wagtail.admin.forms import WagtailAdminModelForm

from core.models import LOT_RE, split_lots

from . import sending
from .models import Announcement, Recipient


def staff_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not (request.user.is_active and request.user.is_staff):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


class AnnouncementForm(WagtailAdminModelForm):
    class Meta:
        model = Announcement
        fields = ["subject", "body", "lots"]
        labels = {"body": "Message"}

    def clean_lots(self):
        lots = split_lots(self.cleaned_data["lots"])
        bad = [lot for lot in lots if not LOT_RE.match(lot)]
        if bad:
            raise forms.ValidationError(f"“{bad[0]}” doesn't look like a lot number.")
        return ", ".join(lots)


@staff_required
def index(request):
    items = list(Announcement.objects.select_related("created_by", "sent_by"))
    for a in items:
        a.c = a.counts()
    return render(request, "announcements/admin/index.html", {
        "items": items, "page_title": "Announcements", "header_icon": "mail",
        "sent_24h": sending.sent_last_24h(), "limit": sending.daily_limit()})


@staff_required
def edit(request, pk=None):
    a = get_object_or_404(Announcement, pk=pk) if pk else None
    if a and a.status != Announcement.Status.DRAFT:
        messages.error(request, "This announcement has been sent and can't be changed.")
        return redirect("announcements_admin:detail", a.pk)
    form = AnnouncementForm(request.POST or None, instance=a)
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        if not a.created_by_id:
            a.created_by = request.user
        a.save()
        messages.success(request, "Saved. Check the preview, send yourself a test, then send it.")
        return redirect("announcements_admin:detail", a.pk)
    return render(request, "announcements/admin/edit.html", {
        "form": form, "media": form.media, "object": a,
        "page_title": "Edit announcement" if a else "New announcement", "header_icon": "mail",
        "action_url": request.get_full_path(), "submit_button_label": "Save draft",
        "submit_button_active_label": "Saving…"})


@staff_required
def detail(request, pk):
    a = get_object_or_404(Announcement.objects.select_related("created_by", "sent_by"), pk=pk)
    draft = a.status == Announcement.Status.DRAFT
    ctx = {"a": a, "draft": draft, "page_title": a.subject, "header_icon": "mail",
           "preview": sending.build_message(a, request.user, request.user.email).alternatives[0][0],
           "sent_24h": sending.sent_last_24h(), "limit": sending.daily_limit(),
           "reply_to": sending.contact_email()}
    if draft:
        ctx["audience"] = list(sending.audience(a))
        ctx["opted_out"] = sending.opted_out_count(a)
    else:
        ctx["c"] = a.counts()
        ctx["recipients"] = a.recipients.all()
    return render(request, "announcements/admin/detail.html", ctx)


@staff_required
@require_POST
def send_test(request, pk):
    a = get_object_or_404(Announcement, pk=pk)
    try:
        sending.send_test(a, request.user)
        messages.success(request, f"Test sent to {request.user.email}.")
    except Exception as e:
        messages.error(request, f"The test didn't send: {e}")
    return redirect("announcements_admin:detail", a.pk)


@staff_required
@require_POST
def send(request, pk):
    a = get_object_or_404(Announcement, pk=pk)
    expected = request.POST.get("count")
    if request.POST.get("confirm") != "on":
        messages.error(request, "Tick the box to confirm, then press Send.")
    elif expected != str(sending.audience(a).count()):
        messages.error(request, "The list of members changed while you were looking. Check the count and send again.")
    else:
        n = sending.queue(a, request.user)
        messages.success(request, f"Sending to {n} member{'s' if n != 1 else ''}. "
                                  "It goes out within a minute; this page shows the progress.")
    return redirect("announcements_admin:detail", a.pk)


@staff_required
@require_POST
def retry(request, pk):
    a = get_object_or_404(Announcement, pk=pk)
    n = sending.retry_failed(a)
    messages.success(request, f"Trying {n} failed address{'es' if n != 1 else ''} again.")
    return redirect("announcements_admin:detail", a.pk)


@staff_required
@require_POST
def copy(request, pk):
    a = get_object_or_404(Announcement, pk=pk)
    new = Announcement.objects.create(subject=a.subject, body=a.body, lots=a.lots, created_by=request.user)
    messages.success(request, "Copied to a new draft.")
    return redirect("announcements_admin:edit", new.pk)


@staff_required
@require_POST
def delete(request, pk):
    a = get_object_or_404(Announcement, pk=pk, status=Announcement.Status.DRAFT)
    a.delete()
    messages.success(request, "Draft deleted.")
    return redirect("announcements_admin:index")
