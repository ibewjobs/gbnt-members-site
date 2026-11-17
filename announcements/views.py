"""Public side: the unsubscribe link in each email, and the setting on My account."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from core.site import site_name

from .sending import set_opt_out, user_for_token


@csrf_exempt  # the link's signed token is the proof; mail apps post here for one-click unsubscribe
@require_http_methods(["GET", "POST"])
def unsubscribe(request, token):
    user = user_for_token(token)
    member = getattr(user, "member", None) if user else None
    if member is None:
        return render(request, "announcements/unsubscribe.html", {"invalid": True}, status=404)
    if request.method == "POST":
        if request.POST.get("List-Unsubscribe") == "One-Click":      # RFC 8058, from the mail app
            set_opt_out(user, True)
            return HttpResponse("Unsubscribed.", content_type="text/plain")
        set_opt_out(user, request.POST.get("action") != "resubscribe")
        member.refresh_from_db()
        return render(request, "announcements/unsubscribe.html",
                      {"member": member, "email": user.email, "done": True, "site_name": site_name()})
    return render(request, "announcements/unsubscribe.html",
                  {"member": member, "email": user.email, "site_name": site_name()})


@login_required
@require_POST
def account_setting(request):
    wants = request.POST.get("announcements") == "on"
    if set_opt_out(request.user, not wants):
        messages.success(request, "You'll get announcement emails." if wants else
                         "Announcement emails are turned off. You'll still get sign-in codes and password resets.")
    return redirect("my_account")
