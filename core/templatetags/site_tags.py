from django import template

from core import site

register = template.Library()


@register.simple_tag
def site_name():
    return site.site_name()


@register.simple_tag
def site_url():
    return site.site_url()


@register.filter
def code_prompt(device):
    """The sentence above the code box at sign-in, by kind of device."""
    from django_otp.plugins.otp_email.models import EmailDevice
    from django_otp.plugins.otp_totp.models import TOTPDevice
    from two_factor.plugins.email.utils import mask_email

    if isinstance(device, EmailDevice):
        email = device.email or device.user.email
        return (f"We emailed a 6-digit code to {mask_email(email)}. It's good for 24 hours, and if you "
                "asked more than once, it's the same code each time. "
                "Check your spam or junk folder if it doesn't arrive.")
    if isinstance(device, TOTPDevice):
        return "Enter the 6-digit code from your authenticator app."
    return "Enter your sign-in code."
