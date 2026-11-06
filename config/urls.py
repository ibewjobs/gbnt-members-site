from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, reverse_lazy
from two_factor.urls import urlpatterns as tf_urls

from core import views
from core.admin_site import StaffAdminSite

# Admin pages require a staff account verified with the authenticator app
admin.site.__class__ = StaffAdminSite

pw = "account/password/"

urlpatterns = [
    path("", views.home, name="home"),
    path("healthz", views.healthz, name="healthz"),
    path("members/", views.members, name="members"),

    # Our versions of two_factor's login and setup pages (same paths, so they take precedence)
    path("account/login/", views.EmailLoginView.as_view(), name="login"),
    path("account/two_factor/setup/", views.AuthenticatorSetupView.as_view(), name="setup"),
    path("account/logout/", auth_views.LogoutView.as_view(next_page="home"), name="logout"),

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
]
