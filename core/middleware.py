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
