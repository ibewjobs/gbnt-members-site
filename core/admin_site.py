from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice
from two_factor.admin import AdminSiteOTPRequired


class StaffAdminSite(AdminSiteOTPRequired):
    """Admin needs a staff account verified with the authenticator app (or a backup code).
    A member's emailed code is never enough for the admin, even on a staff account."""

    def has_permission(self, request):
        if not super().has_permission(request):
            return False
        return isinstance(getattr(request.user, "otp_device", None), (TOTPDevice, StaticDevice))
