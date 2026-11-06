"""The site's name and address, in one place.

Name: Wagtail -> Settings -> Sites -> Site name (falls back to DEFAULT_SITE_NAME).
Address: SITE_URL in .env (used in email links)."""
from urllib.parse import urlparse

from django.conf import settings
from django.utils.functional import lazy

DEFAULT_SITE_NAME = "GBNT Working Group"


def site_name():
    try:
        from wagtail.models import Site
        site = Site.objects.filter(is_default_site=True).only("site_name").first()
        if site and site.site_name:
            return site.site_name
    except Exception:  # database not ready yet (first migrate, build step)
        pass
    return DEFAULT_SITE_NAME


def site_url():
    return settings.SITE_URL


def site_domain():
    return urlparse(settings.SITE_URL).hostname or "localhost"


# For settings that are read when a message is sent (looked up fresh each time)
lazy_site_name = lazy(site_name, str)
lazy_from_email = lazy(lambda: f"{site_name()} <{settings.DEFAULT_FROM_ADDRESS}>", str)
lazy_code_subject = lazy(lambda: f"Your {site_name()} sign-in code", str)
