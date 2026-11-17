from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST
from wagtail.models import Page

from core.models import Member

from .models import SignOn, sign_on_block


DONE_KEY = "sign_on_done"


def can_sign(user):
    if not user.is_authenticated or not user.is_active:
        return False
    if user.is_staff:
        return True
    member = getattr(user, "member", None)
    return bool(member and member.status == Member.Status.APPROVED)


def is_open(block):
    return not block["closes"] or timezone.now() < block["closes"]


@require_POST
def toggle(request, page_id):
    page = get_object_or_404(Page, pk=page_id, live=True).specific
    block = sign_on_block(page)
    back = page.url + "#sign-on"
    if block is None or not can_sign(request.user) \
            or not all(r.accept_request(request) for r in page.get_view_restrictions()):
        messages.error(request, "You can't sign on to this page.")
        return redirect(back if block else "/")
    if not is_open(block):
        messages.error(request, "This list is closed.")
        return redirect(back)
    if request.POST.get("signed") == "on":
        SignOn.objects.get_or_create(page=page, user=request.user)
        result = "added"
    else:
        SignOn.objects.filter(page=page, user=request.user).delete()
        result = "removed"
    # Shown inside the sign-on block (see sign_on_tags), next to the Save button
    request.session[DONE_KEY] = {"page": page.pk, "result": result}
    return redirect(back)
