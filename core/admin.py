from django.contrib import admin, messages
from django.db.models import Count
from django.utils.html import format_html_join

from . import accounts
from .models import Lot, Member


class LotInline(admin.TabularInline):
    model = Lot
    extra = 0


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "lots", "status", "shared_lots", "created", "signup_ip")
    list_filter = ("status",)
    search_fields = ("user__first_name", "user__last_name", "user__email", "lots__number", "phone")
    readonly_fields = ("user", "signup_ip", "created", "approved_at", "approved_by", "shared_lots")
    fields = ("user", "status", "phone", "signup_ip", "created", "approved_at", "approved_by", "shared_lots")
    inlines = [LotInline]
    actions = ["approve_members", "suspend_members"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user").prefetch_related("lots")

    @admin.display(description="Name", ordering="user__last_name")
    def name(self, obj):
        return obj.user.get_full_name()

    @admin.display(description="Email", ordering="user__email")
    def email(self, obj):
        return obj.user.email

    @admin.display(description="Lots")
    def lots(self, obj):
        return ", ".join(l.number for l in obj.lots.all())

    @admin.display(description="Lots also claimed by")
    def shared_lots(self, obj):
        """Other accounts listing the same lot numbers: check these against the roster."""
        numbers = [l.number for l in obj.lots.all()]
        others = (Member.objects.filter(lots__number__in=numbers).exclude(pk=obj.pk)
                  .select_related("user").distinct())
        if not others:
            return "—"
        return format_html_join(", ", "{} ({})", ((o, o.lot_list) for o in others))

    @admin.action(description="Approve selected members (emails them)")
    def approve_members(self, request, queryset):
        n = 0
        for m in queryset.select_related("user"):
            if m.status in (Member.Status.PENDING, Member.Status.SUSPENDED):
                accounts.approve(m, by=request.user)
                n += 1
        skipped = queryset.count() - n
        self.message_user(request, f"Approved {n}." + (f" Skipped {skipped} (email not confirmed or already approved)." if skipped else ""),
                          messages.SUCCESS)

    @admin.action(description="Suspend selected members (signs them out everywhere)")
    def suspend_members(self, request, queryset):
        n = 0
        for m in queryset.select_related("user"):
            if m.user.is_staff:
                continue
            accounts.suspend(m)
            n += 1
        self.message_user(request, f"Suspended {n}.", messages.SUCCESS)
