from django.contrib import messages
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods
from two_factor.plugins.registry import registry
from two_factor.views import LoginView, SetupView

from . import accounts
from .forms import CodeForm, EmailAuthenticationForm, SignupForm
from .models import Member


def media_image(request, path):
    """Image files (originals and resized copies), served only to visitors allowed to see them.

    An image in a private collection (e.g. "Members only") is only served to visitors who pass
    that collection's privacy setting; anyone else gets "not found", even with the exact link.
    Documents never come through here: the path is normalized first, so tricks like
    images/../documents/... are refused."""
    import posixpath

    from django.conf import settings
    from django.http import Http404
    from django.views.static import serve
    from wagtail.images import get_image_model

    clean = posixpath.normpath(path).lstrip("/")
    if clean.startswith("original_images/"):
        image = get_image_model().objects.filter(file=clean).select_related("collection").first()
    elif clean.startswith("images/"):
        rendition = (get_image_model().get_rendition_model().objects.filter(file=clean)
                     .select_related("image__collection").first())
        image = rendition.image if rendition else None
    else:
        raise Http404
    if image is None:
        raise Http404
    restrictions = image.collection.get_view_restrictions()
    if not all(r.accept_request(request) for r in restrictions):
        raise Http404
    response = serve(request, clean, document_root=settings.MEDIA_ROOT)
    if restrictions:
        response["Cache-Control"] = "private, max-age=3600"  # browsers may keep it; shared caches may not
    return response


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

    def get_form(self, step=None, **kwargs):
        form = super().get_form(step=step, **kwargs)
        if "otp_token" in form.fields:
            form.fields["otp_token"].label = "Code"
        return form

    def render(self, form=None, **kwargs):
        member = getattr(form, "unconfirmed_member", None)
        if member is not None:
            # Signed up but never entered the code (left the page, code expired, other device):
            # the right password proves it's them, so send a fresh code and go back to the code page.
            self.storage.reset()
            self.request.session[SESSION_KEY] = member.pk
            if accounts.can_resend(member):
                accounts.send_code(member)
                messages.info(self.request, "Your email address isn't confirmed yet. We've emailed you a new code.")
            else:
                messages.info(self.request, "Your email address isn't confirmed yet. We emailed you a code a moment ago.")
            return redirect("signup_verify")
        if self.steps.current == self.TOKEN_STEP and not (form and form.is_bound and not form.is_valid()):
            # Instead of LoginView.render's generate_challenge(): re-send a still-valid emailed code
            # rather than replacing it, so a member who tried twice isn't left with a dead first email.
            accounts.send_login_code(self.get_device())
            return super(LoginView, self).render(form, **kwargs)
        return super().render(form, **kwargs)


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
        return redirect("/members/")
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
