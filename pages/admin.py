import csv

from django.contrib import admin
from django.http import HttpResponse
from django.utils import timezone

from .models import SignOn


class PageFilter(admin.SimpleListFilter):
    title = "page"
    parameter_name = "page"

    def lookups(self, request, model_admin):
        pages = {s.page_id: s.page.title for s in SignOn.objects.select_related("page")}
        return sorted(pages.items(), key=lambda p: p[1])

    def queryset(self, request, queryset):
        return queryset.filter(page_id=self.value()) if self.value() else queryset


@admin.register(SignOn)
class SignOnAdmin(admin.ModelAdmin):
    """Members who signed on to a page. Filter by page, then export the list to send with the letter."""
    list_display = ("name", "email", "lots", "page", "created", "active")
    list_filter = (PageFilter,)
    search_fields = ("name", "user__first_name", "user__last_name", "user__email", "page__title")
    ordering = ("page", "created")
    actions = ["export_csv"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user", "user__member", "page") \
            .prefetch_related("user__member__lots")

    def has_add_permission(self, request):
        return False   # names are added by members themselves

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Name", ordering="name")
    def name(self, obj):
        return obj.display_name

    @admin.display(description="Email")
    def email(self, obj):
        return obj.user.email if obj.user_id else "(account deleted)"

    @admin.display(description="Lots")
    def lots(self, obj):
        member = getattr(obj.user, "member", None) if obj.user_id else None
        return ", ".join(l.number for l in member.lots.all()) if member else ""

    @admin.display(description="Account active", boolean=True)
    def active(self, obj):
        return bool(obj.user_id and obj.user.is_active)

    @admin.action(description="Export selected to CSV (name, lots, email, date)")
    def export_csv(self, request, queryset):
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="sign-ons-{timezone.localdate()}.csv"'
        w = csv.writer(response)
        w.writerow(["Page", "Name", "Lots", "Email", "Signed on", "Account active"])
        for s in queryset.order_by("page", "created"):
            w.writerow([s.page.title, self.name(s), self.lots(s), self.email(s),
                        timezone.localtime(s.created).strftime("%Y-%m-%d %H:%M"), "yes" if self.active(s) else "no (deleted)" if not s.user_id else "no"])
        return response
