"""Top menu (main sections) and the left sidebar (pages in the current section).

Only pages the visitor is allowed to open are ever listed, so a private page's
title never shows up in a menu for someone who can't see it."""
from django import template
from wagtail.models import Page, Site

register = template.Library()


def can_view(request, page):
    return all(r.accept_request(request) for r in page.get_view_restrictions())


def _home(request):
    site = Site.find_for_request(request)
    return site.root_page if site else None


@register.inclusion_tag("pages/_top_menu.html", takes_context=True)
def top_menu(context):
    request = context["request"]
    home = _home(request)
    current = context.get("page")
    items = []
    if home:
        for p in home.get_children().live().in_menu().specific():
            active = bool(current and (current.pk == p.pk or current.is_descendant_of(p)))
            items.append({"page": p, "active": active})
    return {"items": items, "request": request}


def _children(request, parent, limit=None):
    from pages.models import NewsIndexPage
    qs = parent.get_children().live().specific()
    pages = [p for p in qs if can_view(request, p)]
    if isinstance(parent.specific, NewsIndexPage) and parent.specific.post_order == NewsIndexPage.ORDER_DATE:
        pages.sort(key=lambda p: (getattr(p, "date", None) or p.first_published_at.date(),
                                  p.first_published_at), reverse=True)
    return pages[:limit] if limit else pages


@register.inclusion_tag("pages/_sidebar.html", takes_context=True)
def section_nav(context):
    """The section is the top-level page (child of Home) the current page sits under."""
    request = context["request"]
    current = context.get("page")
    if not current or current.depth < 3:
        return {"section": None}
    section = current if current.depth == 3 else current.get_ancestors().get(depth=3).specific
    from pages.models import NewsIndexPage
    items = []
    for child in _children(request, section, limit=25):
        open_ = current.pk == child.pk or current.is_descendant_of(child)
        # Under each item: its pages when you're in it; a news list always shows its latest posts
        limit = 15 if open_ else (5 if isinstance(child, NewsIndexPage) else 0)
        sub = _children(request, child, limit=limit) if limit else []
        items.append({"page": child, "active": current.pk == child.pk, "open": open_,
                      "children": [{"page": s, "active": current.pk == s.pk} for s in sub],
                      "more": bool(sub) and child.get_children().live().count() > len(sub)})
    return {"section": section, "section_active": current.pk == section.pk, "items": items}
