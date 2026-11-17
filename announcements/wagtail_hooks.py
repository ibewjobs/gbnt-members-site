from django.urls import include, path, reverse
from wagtail import hooks
from wagtail.admin.menu import MenuItem

from . import admin_views as v

urls = ([
    path("", v.index, name="index"),
    path("new/", v.edit, name="new"),
    path("<int:pk>/", v.detail, name="detail"),
    path("<int:pk>/edit/", v.edit, name="edit"),
    path("<int:pk>/test/", v.send_test, name="test"),
    path("<int:pk>/send/", v.send, name="send"),
    path("<int:pk>/retry/", v.retry, name="retry"),
    path("<int:pk>/copy/", v.copy, name="copy"),
    path("<int:pk>/delete/", v.delete, name="delete"),
], "announcements_admin")


@hooks.register("register_admin_urls")
def register_urls():
    return [path("announcements/", include(urls))]


class StaffMenuItem(MenuItem):
    def is_shown(self, request):
        return request.user.is_staff


@hooks.register("register_admin_menu_item")
def register_menu():
    return StaffMenuItem("Announcements", reverse("announcements_admin:index"), icon_name="mail", order=250)
