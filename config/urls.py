from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path, reverse_lazy
from two_factor.urls import urlpatterns as tf_urls
from wagtail import urls as wagtail_urls
from wagtail.admin import urls as wagtailadmin_urls
from wagtail.documents import urls as wagtaildocs_urls

from announcements import views as announcement_views
from core import account_views, views
from pages import sign_on
from core.admin_site import StaffAdminSite

# Admin pages require a staff account verified with the authenticator app
admin.site.__class__ = StaffAdminSite

pw = "account/password/"

urlpatterns = [
    path("healthz", views.healthz, name="healthz"),
    path("members/sign-on/<int:page_id>/", sign_on.toggle, name="sign_on"),

    # Our versions of two_factor's login and setup pages (same paths, so they take precedence)
    path("account/login/", views.EmailLoginView.as_view(), name="login"),
    path("account/two_factor/setup/", views.AuthenticatorSetupView.as_view(), name="setup"),
    path("account/logout/", auth_views.LogoutView.as_view(next_page="/"), name="logout"),

    path("account/", account_views.my_account, name="my_account"),
    path("account/password/change/", account_views.ChangePasswordView.as_view(), name="password_change"),
    path("account/sign-out-others/", account_views.sign_out_others, name="sign_out_others"),
    path("account/delete/", account_views.delete_account, name="delete_account"),
    path("account/deleted/", account_views.account_deleted, name="account_deleted"),
    path("account/announcements/", announcement_views.account_setting, name="announcements_setting"),
    path("announcements/unsubscribe/<str:token>/", announcement_views.unsubscribe, name="announcements_unsubscribe"),
    path("account/signup/", views.signup, name="signup"),
    path("account/signup/verify/", views.signup_verify, name="signup_verify"),
    path("account/signup/sent/", views.signup_sent, name="signup_sent"),
    path("account/signup/done/", views.signup_done, name="signup_done"),

    path(pw + "reset/", auth_views.PasswordResetView.as_view(
        template_name="core/password_reset_form.html",
        email_template_name="core/email/password_reset.txt",
        subject_template_name="core/email/password_reset_subject.txt",
        success_url=reverse_lazy("password_reset_done")), name="password_reset"),
    path(pw + "reset/sent/", auth_views.PasswordResetDoneView.as_view(
        template_name="core/password_reset_done.html"), name="password_reset_done"),
    path(pw + "reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="core/password_reset_confirm.html",
        success_url=reverse_lazy("password_reset_complete")), name="password_reset_confirm"),
    path(pw + "reset/complete/", auth_views.PasswordResetCompleteView.as_view(
        template_name="core/password_reset_complete.html"), name="password_reset_complete"),

    path("", include(tf_urls)),  # rest of /account/two_factor/...
    path("admin/", admin.site.urls),

    # Wagtail: editor, documents (served through a view that checks folder privacy),
    # and image files. Only image folders are served straight from disk; documents never are.
    path("cms/", include(wagtailadmin_urls)),
    path("documents/", include(wagtaildocs_urls)),
    re_path(r"^media/(?P<path>(?:original_images|images)/.+)$", views.media_image),

    path("", include(wagtail_urls)),  # every other URL is a Wagtail page; must stay last
]
