from django import forms
from django.contrib import admin, messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import path, reverse
from django.utils.html import format_html_join

from . import accounts
from .models import LOT_RE, Lot, Member, NicknameGroup, RosterEntry, normalize_lot
from .roster import still_matches


class LotForm(forms.ModelForm):
    class Meta:
        model = Lot
        fields = ["number"]

    def clean_number(self):
        lot = normalize_lot(self.cleaned_data["number"])     # pad before the duplicate check
        if not LOT_RE.match(lot):
            raise forms.ValidationError(f"“{lot}” doesn't look like a lot number.")
        return lot


class LotInline(admin.TabularInline):
    model = Lot
    form = LotForm
    extra = 0


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "lots", "status", "login_on", "auto_approved", "created", "signup_ip")
    list_filter = ("status", "user__is_active", "auto_approved", "announcements_opt_out")
    search_fields = ("user__first_name", "user__last_name", "user__email", "lots__number", "phone")
    readonly_fields = ("user", "announcements_opt_out_at", "signup_ip", "created", "approved_at", "approved_by", "auto_approved",
                       "match_note", "roster_for_lots", "shared_lots")
    fields = ("user", "status", "announcements_opt_out", "announcements_opt_out_at", "phone", "signup_ip", "created", "approved_at", "approved_by", "auto_approved",
              "match_note", "roster_for_lots", "shared_lots")
    inlines = [LotInline]
    actions = ["approve_members", "suspend_members", "check_against_roster"]

    @admin.display(description="Roster for these lots")
    def roster_for_lots(self, obj):
        numbers = [l.number for l in obj.lots.all()]
        entries = RosterEntry.objects.filter(lot__in=numbers)
        if not entries:
            return "None of these lots are on the roster"
        return format_html_join(", ", "{}: {}", ((e.lot, e.members) for e in entries))

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user").prefetch_related("lots")

    @admin.display(description="Login on", boolean=True, ordering="user__is_active")
    def login_on(self, obj):
        return obj.user.is_active

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "status" in form.changed_data and obj.status == Member.Status.APPROVED and not obj.user.is_active:
            messages.warning(request, (
                f"{obj.user.get_full_name() or obj.user.email} is marked Approved, but their login isn't turned on, "
                "so they can't sign in or get announcements. To approve a new member, set Status back to "
                "Awaiting approval, save, then select them in the list and use the Approve action. That turns on "
                "their login, sets up their sign-in codes and emails them."))

    @admin.display(description="Name", ordering="user__last_name")
    def name(self, obj):
        return obj.user.get_full_name()

    @admin.display(description="Email", ordering="user__email")
    def email(self, obj):
        return obj.user.email

    @admin.display(description="Lots")
    def lots(self, obj):
        return ", ".join(l.number for l in obj.lots.all())

    @admin.display(description="Lots also claimed by (site accounts)")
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

    @admin.action(description="Check selected pending members against the roster")
    def check_against_roster(self, request, queryset):
        approved = checked = 0
        for m in queryset.filter(status=Member.Status.PENDING).select_related("user"):
            checked += 1
            approved += accounts.review_against_roster(m)
        self.message_user(request, f"Checked {checked} pending account(s): {approved} matched and were approved; "
                                   f"the rest stay pending with the reason under Roster check.", messages.INFO)

    @admin.action(description="Suspend selected members (signs them out everywhere)")
    def suspend_members(self, request, queryset):
        n = 0
        for m in queryset.select_related("user"):
            if m.user.is_staff:
                continue
            accounts.suspend(m)
            n += 1
        self.message_user(request, f"Suspended {n}.", messages.SUCCESS)


@admin.register(RosterEntry)
class RosterEntryAdmin(admin.ModelAdmin):
    """The MAAS roster. Saving or deleting an entry opens a review of site accounts on that lot."""
    list_display = ("lot", "membership", "members", "date_purchased", "site_accounts")
    search_fields = ("lot", "membership", "members")
    ordering = ("lot", "membership")
    fields = ("lot", "membership", "members", "date_purchased", "notes", "updated")
    readonly_fields = ("updated",)

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)   # delete one at a time, so each change gets its review
        return actions

    @admin.display(description="Site accounts")
    def site_accounts(self, obj):
        return Member.objects.filter(lots__number=obj.lot).distinct().count() or ""

    # --- after a change, review the site accounts on the affected lot(s) ---
    def get_urls(self):
        return [path("review/", self.admin_site.admin_view(self.review_view), name="core_rosterentry_review")] \
            + super().get_urls()

    def _review_redirect(self, lots):
        lots = sorted({l for l in lots if l})
        return HttpResponseRedirect(reverse("admin:core_rosterentry_review") + "?lots=" + ",".join(lots))

    def save_model(self, request, obj, form, change):
        request._roster_lots = {obj.lot, form.initial.get("lot", "") if change else ""}
        super().save_model(request, obj, form, change)
        request._roster_lots.add(obj.lot)

    def response_add(self, request, obj, post_url_continue=None):
        super().response_add(request, obj, post_url_continue)
        return self._review_redirect(getattr(request, "_roster_lots", {obj.lot}))

    def response_change(self, request, obj):
        super().response_change(request, obj)
        return self._review_redirect(getattr(request, "_roster_lots", {obj.lot}))

    def delete_model(self, request, obj):
        request._roster_lots = {obj.lot}
        super().delete_model(request, obj)

    def response_delete(self, request, obj_display, obj_id):
        super().response_delete(request, obj_display, obj_id)
        return self._review_redirect(getattr(request, "_roster_lots", set()))

    def review_view(self, request):
        if not self.has_change_permission(request):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        from .models import normalize_lot
        lots = [normalize_lot(l) for l in request.GET.get("lots", "").split(",") if l.strip()]
        affected = []
        for lot in lots:
            members = (Member.objects.filter(status=Member.Status.APPROVED, lots__number=lot, user__is_staff=False)
                       .select_related("user").prefetch_related("lots").distinct())
            for m in members:
                if still_matches(m, lot):
                    continue
                others = [l.number for l in m.lots.all() if l.number != lot]
                affected.append({
                    "member": m, "lot": lot, "others": others,
                    "key": f"{m.pk}:{lot}",
                    "preselect": m.auto_approved,
                })
        if request.method == "POST":
            chosen = set(request.POST.getlist("apply"))
            done = {"lot_removed": 0, "paused": 0}
            for a in affected:
                if a["key"] in chosen:
                    done[accounts.remove_lot(a["member"], a["lot"], by=request.user)] += 1
            self.message_user(request, f"Removed a lot from {done['lot_removed']} account(s) that still have other "
                                       f"lots; paused {done['paused']} account(s) that lost their last lot.",
                              messages.SUCCESS)
            return HttpResponseRedirect(reverse("admin:core_rosterentry_changelist"))
        context = {**self.admin_site.each_context(request), "title": "Review site accounts after roster change",
                   "lots": lots, "affected": affected, "opts": self.model._meta}
        return render(request, "admin/core/rosterentry/review.html", context)


@admin.register(NicknameGroup)
class NicknameGroupAdmin(admin.ModelAdmin):
    list_display = ("names",)
    search_fields = ("names",)
