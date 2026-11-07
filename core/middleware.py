"""Real client IP behind Caddy.

Caddy is the only way into the app (it's published on 127.0.0.1 only), and Caddy
replaces any X-Forwarded-For an outside client sends with that client's real
address. So the rightmost X-Forwarded-For entry is the visitor; without this,
every visitor would look like Docker's internal gateway address.
"""


def client_ip(request):
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        return xff.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR")


class RealIPMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        ip = client_ip(request)
        if ip:
            request.META["REMOTE_ADDR"] = ip
        return self.get_response(request)


class EditorRequiresAuthenticator:
    """The Wagtail editor (/cms/) needs an editor account verified with the authenticator app
    (or a backup code), the same rule as /admin/. A member's emailed code is never enough.

    - not signed in               -> sign-in page, then back to the editor
    - signed in, not an editor    -> "this area is for editors" page
    - editor with no authenticator -> authenticator setup
    - editor signed in some other way (e.g. emailed code) -> page explaining how to sign in again
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/cms/"):
            from django.contrib.auth.views import redirect_to_login
            from django.shortcuts import redirect, render
            from django_otp.plugins.otp_static.models import StaticDevice
            from django_otp.plugins.otp_totp.models import TOTPDevice

            user = request.user
            if not user.is_authenticated:
                nxt = "/cms/" if request.path.startswith("/cms/login") else request.get_full_path()
                return redirect_to_login(nxt, "/account/login/")
            if isinstance(getattr(user, "otp_device", None), (TOTPDevice, StaticDevice)):
                return self.get_response(request)
            if not user.has_perm("wagtailadmin.access_admin"):
                return render(request, "core/editor_access.html", {"reason": "not_editor"}, status=403)
            if not TOTPDevice.objects.filter(user=user, confirmed=True).exists():
                return redirect("two_factor:setup")
            return render(request, "core/editor_access.html", {"reason": "sign_in_again"}, status=403)
        return self.get_response(request)
