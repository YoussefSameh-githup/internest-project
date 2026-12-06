"""Links between bilingual public pages that keep the visitor's language.

/en/... pages are English by URL, not by cookie, so a plain {% url 'privacy' %} on /en/ sends an English visitor
(who has no language cookie, e.g. arriving from search) to the Arabic page. {% public_url 'privacy' %} returns the
/en/ twin while English is active, and the normal URL otherwise or when the page has no English twin.
"""
from django import template
from django.urls import NoReverseMatch, reverse
from django.utils.translation import get_language

register = template.Library()


@register.simple_tag
def public_url(name):
    if (get_language() or "ar").startswith("en"):
        try:
            return reverse(f"{name}_en")
        except NoReverseMatch:
            pass
    return reverse(name)
