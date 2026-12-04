"""Crawler, uptime and ops endpoints: /robots.txt, /sitemap.xml, /llms.txt, /healthz/, /ops/sentry-check/."""
from xml.sax.saxutils import escape

from django.db import DatabaseError, connection
from django.http import Http404, HttpResponse, JsonResponse
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import Internship
from .seo import PRIVATE_PREFIXES, PUBLIC_PAGES, absolute


@require_GET
def robots_txt(request):
    lines = ["User-agent: *", "Allow: /", *(f"Disallow: {prefix}" for prefix in PRIVATE_PREFIXES), "",
             f"Sitemap: {absolute(request, reverse('sitemap'))}"]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")


@require_GET
def sitemap_xml(request):
    """Lightweight sitemap: every public page in Arabic and English, each with its hreflang alternates (Arabic is
    x-default), plus every open opportunity."""
    entries = []
    for name in PUBLIC_PAGES:
        ar, en = absolute(request, reverse(name)), absolute(request, reverse(f"{name}_en"))
        alternates = "".join(f'<xhtml:link rel="alternate" hreflang="{code}" href="{escape(href)}"/>'
                             for code, href in (("ar", ar), ("en", en), ("x-default", ar)))
        entries += [f"<url><loc>{escape(loc)}</loc>{alternates}</url>" for loc in (ar, en)]
    for pk, created in Internship.objects.open().values_list("pk", "created_at"):
        loc = absolute(request, reverse("internship_detail", args=[pk]))
        entries.append(f"<url><loc>{escape(loc)}</loc><lastmod>{created.date().isoformat()}</lastmod></url>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
           f'xmlns:xhtml="http://www.w3.org/1999/xhtml">{"".join(entries)}</urlset>\n')
    return HttpResponse(xml, content_type="application/xml; charset=utf-8")


# Public pages listed in /llms.txt, with a short English label. Only pages already in PUBLIC_PAGES.
LLMS_PAGES = (
    ("landing", "Home"), ("faq", "Questions about Internest"), ("trust", "Why trust Internest?"),
    ("university_landing", "Internest for universities"), ("privacy", "Privacy policy"), ("terms", "Terms"),
    ("refund_policy", "Refund policy"), ("contact", "Contact"),
)


@require_GET
def llms_txt(request):
    """/llms.txt (llmstxt.org format): a plain summary of Internest and its public pages for AI agents.

    An optional, low-cost experiment: Google Search ignores this file and no major AI search system has confirmed
    reading it. Every line restates public facts already on the site (seo.DESCRIPTIONS, faq.py); nothing private.
    """
    from django.utils import translation

    from . import faq
    from .seo import DESCRIPTIONS

    with translation.override("en"):
        about = {e["id"]: e["answer"] for e in faq.items("en")}
        pages = [f"- [{label}]({absolute(request, reverse(f'{name}_en'))}): {DESCRIPTIONS[name]}" for name, label in LLMS_PAGES]
        lines = [
            "# Internest", "",
            f"> {about['what']}", "",
            f"Internest is available in Arabic ({absolute(request, '/')}) and English "
            f"({absolute(request, reverse('landing_en'))}).", "",
            "## Key facts", "",
            f"- Students: {about['free_students']}",
            f"- Companies: {about['free_companies']}",
            f"- Verification: {about['verified']}",
            f"- Limits: {about['guarantee']}",
            f"- Privacy: {about['contact_details']}", "",
            "## Public pages", "", *pages, "",
        ]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


@require_GET
@never_cache
def healthz(request):
    """Uptime monitors: 200 {"status": "ok"} when the app and its database answer, else 503."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return JsonResponse({"status": "error", "database": "down"}, status=503)
    return JsonResponse({"status": "ok", "database": "ok"})


@require_GET
@never_cache
def sentry_check(request):
    """Superusers only: send one test error from THIS web worker and show whether Sentry stored it.

    The real end-to-end check on PythonAnywhere (`manage.py sentry_test` runs in a console, where threads work)."""
    if not request.user.is_superuser:
        raise Http404
    from .observability import send_check

    return JsonResponse(send_check("/ops/sentry-check/"))
