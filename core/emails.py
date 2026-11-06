from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string


def send(to, template, context, subject):
    body = render_to_string(f"core/email/{template}.txt", context)
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to] if isinstance(to, str) else to)
