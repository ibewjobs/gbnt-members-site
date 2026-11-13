"""My account: members see their details, change password, sign out other devices, delete account."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.contrib.sessions.models import Session
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import accounts, emails
from .site import site_name


def contact_email():
    return getattr(settings, "CONTACT_EMAIL", "") or settings.DEFAULT_FROM_ADDRESS


def is_staff_like(user):
    return user.is_staff or user.has_perm("wagtailadmin.access_admin")


@login_required
def my_account(request):
    from pages.models import SignOn
    member = getattr(request.user, "member", None)
    sign_ons = SignOn.objects.filter(user=request.user).select_related("page").order_by("-created")
    return render(request, "core/account/my_account.html", {
        "member": member, "lots": member.lots.all() if member else [], "sign_ons": sign_ons,
        "contact": contact_email(), "staff": is_staff_like(request.user),
    })


class ChangePasswordView(PasswordChangeView):
    template_name = "core/account/password_change.html"
    success_url = reverse_lazy("my_account")

    def form_valid(self, form):
        response = super().form_valid(form)   # keeps this session; signs out all others
        messages.success(self.request, "Password changed. Other devices have been signed out.")
        return response


def _end_other_sessions(request):
    keep = request.session.session_key
    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if s.session_key != keep and str(s.get_decoded().get("_auth_user_id")) == str(request.user.pk):
            s.delete()


@login_required
@require_POST
def sign_out_others(request):
    _end_other_sessions(request)
    if not is_staff_like(request.user):
        # A new email device voids every "don't ask again on this device" cookie
        from django_otp import login as otp_login
        from django_otp.plugins.otp_email.models import EmailDevice
        EmailDevice.objects.filter(user=request.user).delete()
        device = EmailDevice.objects.create(user=request.user, name="default", confirmed=True)
        otp_login(request, device)
    messages.success(request, "Signed out everywhere else. Other devices will need your password and an emailed code.")
    return redirect("my_account")


@login_required
def delete_account(request):
    user = request.user
    if is_staff_like(user):
        messages.error(request, "Staff and editor accounts are removed by a site administrator.")
        return redirect("my_account")
    error = None
    if request.method == "POST":
        if not user.check_password(request.POST.get("password", "")):
            error = "That password isn't right."
        else:
            member = getattr(user, "member", None)
            info = {"name": user.get_full_name(), "email": user.email,
                    "lots": member.lot_list if member else "", "when": timezone.localtime()}
            accounts.end_sessions(user)
            user.delete()            # sign-on names are kept (see pages.SignOn)
            logout(request)
            if settings.MEMBER_SIGNUP_NOTIFY:
                emails.send(settings.MEMBER_SIGNUP_NOTIFY, "staff_account_deleted", info,
                            f"{site_name()} member deleted their account: {info['name']}")
            return redirect("account_deleted")
    return render(request, "core/account/delete.html", {"error": error})


def account_deleted(request):
    return render(request, "core/account/deleted.html")


class MembersStayOutOfTwoFactorPages:
    """The two-factor settings pages (/account/two_factor/...) are for staff and editors only.
    Members' emailed code is managed by the site, so they can't turn it off."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/account/two_factor/") and request.user.is_authenticated \
                and not is_staff_like(request.user):
            return redirect("my_account")
        return self.get_response(request)
