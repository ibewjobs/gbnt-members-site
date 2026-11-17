"""Site settings. Everything secret or host-specific comes from .env."""
import os
from pathlib import Path

import dj_database_url

from core.site import lazy_code_subject, lazy_from_email, lazy_site_name

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
# The site's address, used in email links. The site's name is set in the editor:
# Wagtail -> Settings -> Sites -> Site name.
SITE_URL = os.environ.get("SITE_URL", "https://gbnt.us").rstrip("/")
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_otp",
    "django_otp.plugins.otp_static",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_email",
    "two_factor",
    "two_factor.plugins.email",
    "axes",
    "core",
    "pages",
    "announcements",
    # Wagtail (content editor at /cms/)
    "wagtail.contrib.redirects",
    "wagtail.contrib.settings",
    "wagtail.embeds",
    "wagtail.sites",
    "wagtail.users",
    "wagtail.snippets",
    "wagtail.documents",
    "wagtail.images",
    "wagtail.search",
    "wagtail.admin",
    "wagtail",
    "modelcluster",
    "taggit",
    "django_filters",
]

MIDDLEWARE = [
    "core.middleware.RealIPMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "core.middleware.EditorRequiresAuthenticator",
    "core.account_views.MembersStayOutOfTwoFactorPages",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "wagtail.contrib.redirects.middleware.RedirectMiddleware",
    "axes.middleware.AxesMiddleware",  # must stay last
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],  # project overrides (e.g. two_factor/_base.html)
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "wagtail.contrib.settings.context_processors.settings",
            ],
        },
    },
]

# Postgres in production (DATABASE_URL); falls back to SQLite for local tinkering
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/Los_Angeles"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# Uploads (Wagtail images and documents) live on the "media" Docker volume
MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "/media/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Wagtail ---------------------------------------------------------------
WAGTAIL_SITE_NAME = lazy_site_name()
WAGTAILADMIN_BASE_URL = SITE_URL
WAGTAILSEARCH_BACKENDS = {"default": {"BACKEND": "wagtail.search.backends.database"}}
# Private pages and documents send visitors to our sign-in page
WAGTAIL_FRONTEND_LOGIN_URL = "/account/login/"
# Editors reset passwords through the site's own reset page, not Wagtail's
WAGTAIL_PASSWORD_RESET_ENABLED = False
# Documents are always served through Django, which checks folder privacy first
WAGTAILDOCS_SERVE_METHOD = "serve_view"
WAGTAILDOCS_EXTENSIONS = ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "rtf", "txt", "csv",
                          "jpg", "jpeg", "png", "zip"]
WAGTAILDOCS_MAX_UPLOAD_SIZE = 25 * 1024 * 1024
WAGTAILIMAGES_MAX_UPLOAD_SIZE = 20 * 1024 * 1024
# No Gravatar profile pictures in the editor (they'd send each editor's email hash to gravatar.com)
WAGTAIL_GRAVATAR_PROVIDER_URL = None

# --- Email (Mailcow). Without EMAIL_HOST, emails print to the app's log instead. ---
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = True
    EMAIL_TIMEOUT = 15
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
# Sender: "<site name> <address>". DEFAULT_FROM_EMAIL in .env overrides the whole thing.
DEFAULT_FROM_ADDRESS = os.environ.get("DEFAULT_FROM_ADDRESS", "noreply@gbnt.us")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL") or lazy_from_email()
SERVER_EMAIL = DEFAULT_FROM_EMAIL
# Announcement emails: at most this many per 24 hours (Brevo free plan allows 300/day in all;
# the rest is left for sign-in codes and signup emails). Extra copies wait and go out later.
ANNOUNCEMENT_DAILY_LIMIT = int(os.environ.get("ANNOUNCEMENT_DAILY_LIMIT", "250"))
# Who gets an email when a new member confirms their address and needs approval
MEMBER_SIGNUP_NOTIFY = [e.strip() for e in os.environ.get("MEMBER_SIGNUP_NOTIFY", "").split(",") if e.strip()]

# --- Sessions: stay signed in 90 days, renewed on every visit ---
SESSION_COOKIE_AGE = 90 * 24 * 3600
SESSION_SAVE_EVERY_REQUEST = True
PASSWORD_RESET_TIMEOUT = 24 * 3600

# --- Login security -------------------------------------------------------
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",  # must stay first
    "core.backends.EmailBackend",  # sign in with email address (or staff username)
]

# Two-factor: the admin requires an authenticator-app code (plus backup codes)
LOGIN_URL = "two_factor:login"
LOGIN_REDIRECT_URL = "/members/"
LOGOUT_REDIRECT_URL = "/"
from urllib.parse import urlparse as _urlparse
OTP_TOTP_ISSUER = _urlparse(SITE_URL).hostname or "gbnt.us"  # label in authenticator apps
# Members' new-device code, emailed to them
OTP_EMAIL_SUBJECT = lazy_code_subject()
OTP_EMAIL_BODY_TEMPLATE_PATH = "core/email/login_code.txt"
OTP_EMAIL_TOKEN_VALIDITY = 24 * 3600  # emailed sign-in codes last 24 hours

# "Don't ask again on this computer" checkbox on the code step: skips the code
# (not the password) for 30 days in that browser. The cookie is signed and tied
# to the user's password and authenticator, so changing either voids every
# remembered computer.
TWO_FACTOR_REMEMBER_COOKIE_AGE = 30 * 24 * 3600
TWO_FACTOR_REMEMBER_COOKIE_SECURE = not DEBUG
TWO_FACTOR_REMEMBER_COOKIE_HTTPONLY = True
TWO_FACTOR_REMEMBER_COOKIE_SAMESITE = "Lax"

# Lockout: 5 failed logins from one IP address blocks that address for 1 hour.
# Locks by IP only, so an attacker can't lock the real user out by username.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1  # hours
AXES_LOCKOUT_PARAMETERS = ["ip_address"]
AXES_RESET_ON_SUCCESS = True
AXES_CLIENT_IP_CALLABLE = "core.middleware.client_ip"

# Caddy terminates HTTPS and forwards to gunicorn over plain HTTP
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

LOGGING = {
    "version": 1,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
