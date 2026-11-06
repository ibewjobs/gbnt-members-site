from django import template

from core import site

register = template.Library()


@register.simple_tag
def site_name():
    return site.site_name()


@register.simple_tag
def site_url():
    return site.site_url()
