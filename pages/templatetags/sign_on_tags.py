from django import template

from pages.models import SignOn, visible_sign_ons
from pages.sign_on import can_sign, is_open

register = template.Library()


@register.inclusion_tag("pages/blocks/_sign_on_form.html", takes_context=True)
def sign_on_form(context, value):
    request, page = context.get("request"), context.get("page")
    if request is None or page is None:
        return {"show": False}
    if not request.user.is_authenticated:
        # Visitors: just a prompt to sign in; the list and names stay members-only
        return {"show": False, "prompt": True, "page": page, "open": is_open(value)}
    if not can_sign(request.user):
        return {"show": False}
    names = list(visible_sign_ons(page))
    return {
        "show": True, "value": value, "page": page, "request": request,
        "signed": any(s.user_id == request.user.pk for s in names),
        "open": is_open(value), "names": names, "csrf_token": context.get("csrf_token"),
    }
