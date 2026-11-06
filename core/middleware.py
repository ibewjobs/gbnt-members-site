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
    """The Wagtail editor (/cms/) needs an account verified with the authenticator app
    (or a backup code), the same rule as /admin/. A member's emailed code is never enough."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/cms/"):
            from django.contrib.auth.views import redirect_to_login
            from django.http import HttpResponseForbidden
            from django_otp.plugins.otp_static.models import StaticDevice
            from django_otp.plugins.otp_totp.models import TOTPDevice

            user = request.user
            if not user.is_authenticated:
                nxt = "/cms/" if request.path.startswith("/cms/login") else request.get_full_path()
                return redirect_to_login(nxt, "/account/login/")
            if not isinstance(getattr(user, "otp_device", None), (TOTPDevice, StaticDevice)):
                return HttpResponseForbidden(
                    "The editor needs a staff account signed in with the authenticator app.")
        return self.get_response(request)
