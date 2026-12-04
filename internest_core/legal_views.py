"""Public trust pages (required for payment gateways, Google OAuth and universities): privacy, terms, refund, contact."""
import datetime

from django.shortcuts import render

from .page_cache import cache_public_page
from .views import get_user_context

POLICIES_UPDATED = datetime.date(2026, 12, 4)  # change when a policy's content changes (age rule, cookies, unsubscribe)


def _policy(template, page):
    @cache_public_page(ttl=3600)
    def view(request):
        context = get_user_context(request)
        context.update({"page": page, "updated": POLICIES_UPDATED})
        return render(request, f"legal/{template}.html", context)
    view.__name__ = f"{page}_policy"
    return view


privacy = _policy("privacy", "privacy")
terms = _policy("terms", "terms")
refund_policy = _policy("refund", "refund")
contact = _policy("contact", "contact")


@cache_public_page(ttl=3600)
def faq_page(request):
    """Questions about Internest: short, self-contained answers (internest_core/faq.py) plus matching FAQPage JSON-LD."""
    from django.utils.translation import get_language

    from . import faq, seo

    lang = get_language() or "ar"
    entries = faq.items(lang)
    context = get_user_context(request)
    context.update({
        "page": "faq", "updated": faq.FAQ_UPDATED, "faq_items": entries,
        "structured_data": [seo.ld_json(faq.schema(seo.absolute(request, seo.canonical_path(request)), lang, entries))],
    })
    return render(request, "legal/faq.html", context)


@cache_public_page(ttl=600)
def trust_page(request):
    """Why trust Internest? Facts come from internest_core.trust (live counts and the enforced rules), never typed in."""
    from django.utils.translation import gettext as _

    from . import trust
    from .page_cache import cached_value

    context = get_user_context(request)
    context.update({
        "rules": cached_value("trust", "rules", trust.TTL, trust.rules),
        "numbers": trust.numbers(),
        "team": trust.team(),
        "stories": trust.stories(),
        "meta_description": _("How Internest verifies student skills, what it cannot guarantee, and how it protects "
                              "candidate data. Every number is live."),
    })
    return render(request, "trust/trust.html", context)
