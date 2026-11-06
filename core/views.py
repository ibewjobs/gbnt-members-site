from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from two_factor.plugins.registry import registry
from two_factor.views import LoginView, SetupView

from . import accounts
from .forms import CodeForm, EmailAuthenticationForm, SignupForm
from .models import Member


def home(request):
    return render(request, "core/home.html")


def healthz(request):
    """Quick check that the app and database are both up."""
    with connection.cursor() as cur:
        cur.execute("SELECT 1")
    return JsonResponse({"ok": True})


class EmailLoginView(LoginView):
    """Password step takes an email address; members then get an emailed code on new devices."""
    form_list = (
        (LoginView.AUTH_STEP, EmailAuthenticationForm),
        *LoginView.form_list[1:],
    )

    def get_prefix(self, request, *args, **kwargs):
        return "login_view"  # keep the package's form field names


class AuthenticatorSetupView(SetupView):
    """The setup page only offers the authenticator app (staff). Members get email codes
    automatically when they're approved, so they never need this page."""

    def get_available_methods(self):
        return [registry.get_method("generator")]

    def get_prefix(self, request, *args, **kwargs):
        return "setup_view"


SESSION_KEY = "signup_member_id"


@require_http_methods(["GET", "POST"])
def signup(request):
    if request.user.is_authenticated:
        return redirect("members")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        ip = request.META.get("REMOTE_ADDR")
        if data["website"]:                       # bot
            return redirect("signup_sent")
        if accounts.signup_rate_limited(ip):
            form.add_error(None, "Too many signups from this connection. Please try again in an hour.")
        elif accounts.email_in_use(data["email"]):
            # Same screen either way, so the form can't be used to find out who has an account
            accounts.notify_existing_account(data["email"])
            request.session.pop(SESSION_KEY, None)
            return redirect("signup_sent")
        else:
            member = accounts.create_member(data, ip)
            request.session[SESSION_KEY] = member.pk
            return redirect("signup_verify")
    return render(request, "core/signup.html", {"form": form})


def signup_sent(request):
    return render(request, "core/signup_sent.html")


@require_http_methods(["GET", "POST"])
def signup_verify(request):
    member = Member.objects.filter(pk=request.session.get(SESSION_KEY),
                                   status=Member.Status.UNVERIFIED).select_related("user").first()
    if not member:
        return redirect("signup_sent")
    form = CodeForm(request.POST or None)
    if request.method == "POST" and "resend" in request.POST:
        if accounts.can_resend(member):
            accounts.send_code(member)
            messages.info(request, "We sent a new code.")
        else:
            messages.info(request, "Please wait a minute before asking for another code.")
        return redirect("signup_verify")
    if request.method == "POST" and form.is_valid():
        result = accounts.check_code(member, form.cleaned_data["code"])
        if result == "ok":
            request.session.pop(SESSION_KEY, None)
            return redirect("signup_done")
        form.add_error("code", {
            "wrong": "That code isn't right. Check the email and try again.",
            "expired": "That code has expired. Ask for a new one below.",
            "locked": "Too many wrong tries. Ask for a new code below.",
        }[result])
    return render(request, "core/signup_verify.html", {"form": form, "email": member.user.email})


def signup_done(request):
    return render(request, "core/signup_done.html")


@login_required
def members(request):
    member = getattr(request.user, "member", None)
    if not member or member.status != Member.Status.APPROVED:
        if request.user.is_staff:
            return redirect("two_factor:profile")
        return redirect("home")
    if not request.user.is_verified():
        return redirect(f"{reverse('two_factor:login')}?next={reverse('members')}")
    return render(request, "core/members.html", {"member": member})
