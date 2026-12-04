"""AI search / answer-engine readiness (GEO): the public FAQ page, its FAQPage JSON-LD and /llms.txt.

The FAQ and its structured data come from one list (internest_core/faq.py): these tests keep the visible answers,
the schema, the sitemap and /llms.txt in step, and keep private areas out of all of them.
"""
import html
import json
import re
from xml.etree import ElementTree

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from internest_core import faq, seo
from internest_core.site_views import LLMS_PAGES

LD = re.compile(r'<script type="application/ld\+json" nonce="[^"]*">(.*?)</script>', re.S)
H2 = re.compile(r'<h2 id="faq-[a-z_]+">(.*?)</h2>', re.S)


def faq_schema(response):
    blocks = [json.loads(raw) for raw in LD.findall(response.content.decode())]
    return [b for b in blocks if b.get("@type") == "FAQPage"]


@override_settings(SITE_URL="https://internest.app")
class FAQPageTests(TestCase):
    def setUp(self):
        cache.clear()

    def get(self, lang="en"):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = lang
        return self.client.get(reverse("faq"))

    def test_public_indexable_and_canonical(self):
        r = self.get()
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        self.assertNotIn('name="robots" content="noindex', body)
        self.assertNotIn("X-Robots-Tag", r.headers)
        # English served on the Arabic URL (cookie) points search engines at the English URL: no duplicate.
        self.assertIn('<link rel="canonical" href="https://internest.app/en/faq/">', body)
        self.assertEqual(body.count("<h1"), 1)
        self.assertIn(str(seo.DESCRIPTIONS["faq"]), html.unescape(body))

    def test_schema_matches_the_visible_questions_and_answers_in_both_languages(self):
        for lang in ("en", "ar"):
            with self.subTest(lang=lang):
                r = self.get(lang)
                body = html.unescape(r.content.decode())
                schemas = faq_schema(r)
                self.assertEqual(len(schemas), 1)
                entities = schemas[0]["mainEntity"]
                self.assertEqual(schemas[0]["inLanguage"], lang)
                self.assertEqual(len(entities), len(faq.ITEMS))
                visible = [html.unescape(q).strip() for q in H2.findall(r.content.decode())]
                self.assertEqual([e["name"] for e in entities], visible)
                for entity, item in zip(entities, faq.items(lang)):
                    self.assertEqual(entity["acceptedAnswer"]["text"], item["answer"])
                    self.assertIn(item["answer"], body)  # never a schema-only answer

    def test_arabic_page_is_arabic(self):
        body = self.get("ar").content.decode()
        self.assertIn('lang="ar"', body)
        self.assertIn(faq.items("ar")[0]["question"], html.unescape(body))

    def test_every_answer_link_works_for_a_visitor(self):
        for item in faq.items("en"):
            if item["link"]:
                with self.subTest(link=item["link"]):
                    self.assertIn(self.client.get(item["link"]).status_code, (200, 302))

    def test_answers_make_no_unprovable_marketing_claims(self):
        for lang in ("en", "ar"):
            text = " ".join(f"{i['question']} {i['answer']}" for i in faq.items(lang)).lower()
            for claim in ("largest", "#1", "best ", "guaranteed job", "proctored", "أكبر", "الأفضل"):
                self.assertNotIn(claim, text)

    def test_linked_from_every_page_footer_and_the_policy_menu(self):
        self.assertContains(self.client.get(reverse("landing")), f'href="{reverse("faq")}"')
        self.assertContains(self.client.get(reverse("privacy")), f'href="{reverse("faq")}"', count=2)


@override_settings(SITE_URL="https://internest.app")
class CrawlerFilesTests(TestCase):
    def test_sitemap_lists_the_faq_and_robots_allows_it(self):
        sitemap = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("<loc>https://internest.app/faq/</loc>", sitemap)
        self.assertIn("<loc>https://internest.app/en/faq/</loc>", sitemap)
        robots = self.client.get("/robots.txt").content.decode()
        self.assertNotIn("Disallow: /faq/", robots)
        self.assertNotIn("Disallow: /llms.txt", robots)

    def test_llms_txt_summarises_only_public_pages(self):
        r = self.client.get("/llms.txt")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("text/plain"))
        text = r.content.decode()
        self.assertTrue(text.startswith("# Internest\n"))
        self.assertIn(faq.items("en")[0]["answer"], text)
        for name, label in LLMS_PAGES:
            self.assertIn(name, seo.PUBLIC_PAGES)
            self.assertIn(f"[{label}](https://internest.app{reverse(name + '_en')})", text)
        for prefix in seo.NOINDEX_PREFIXES:
            self.assertNotIn(f"https://internest.app{prefix}", text)

    def test_llms_txt_is_english_whatever_the_visitor_language(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "ar"
        self.assertIn("Questions about Internest", self.client.get("/llms.txt").content.decode())


HREFLANG = re.compile(r'<link rel="alternate" hreflang="([a-z-]+)" href="([^"]+)">')
CANONICAL = re.compile(r'<link rel="canonical" href="([^"]+)">')
SWITCH_NEXT = re.compile(r'<input name="next" type="hidden" value="([^"]*)">')


@override_settings(SITE_URL="https://internest.app")
class BilingualURLTests(TestCase):
    """Arabic keeps the original URLs; every public page has an English twin under /en/ with hreflang both ways."""

    def setUp(self):
        cache.clear()  # public pages are cached per language and path (cache_public_page); start from a clean cache

    def get(self, url, lang=None):
        if lang:
            self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = lang
        return self.client.get(url)

    def test_every_public_page_has_an_english_twin_that_is_english_and_self_canonical(self):
        for name in seo.PUBLIC_PAGES:
            with self.subTest(name=name):
                url = reverse(f"{name}_en")
                self.assertTrue(url.startswith("/en/"))
                r = self.get(url, lang="ar")  # the /en/ URL wins over an Arabic cookie
                self.assertEqual(r.status_code, 200)
                body = r.content.decode()
                self.assertIn('lang="en"', body)
                self.assertEqual(CANONICAL.findall(body), [f"https://internest.app{url}"])
                self.assertEqual(r["Content-Language"], "en")

    def test_arabic_urls_unchanged_and_arabic_by_default(self):
        for name in seo.PUBLIC_PAGES:
            with self.subTest(name=name):
                url = reverse(name)
                self.assertFalse(url.startswith("/en/"))
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                self.assertIn('lang="ar"', r.content.decode())
                self.assertEqual(CANONICAL.findall(r.content.decode()), [f"https://internest.app{url}"])

    def test_hreflang_pairs_are_reciprocal_with_arabic_as_x_default(self):
        for name in seo.PUBLIC_PAGES:
            ar, en = f"https://internest.app{reverse(name)}", f"https://internest.app{reverse(name + '_en')}"
            expected = [("ar", ar), ("en", en), ("x-default", ar)]
            for url in (reverse(name), reverse(f"{name}_en")):
                with self.subTest(url=url):
                    self.assertEqual(HREFLANG.findall(self.client.get(url).content.decode()), expected)

    def test_english_served_on_an_arabic_url_canonicalises_to_the_english_url(self):
        body = self.get(reverse("terms"), lang="en").content.decode()
        self.assertIn('lang="en"', body)
        self.assertEqual(CANONICAL.findall(body), ["https://internest.app/en/terms/"])

    def test_language_switcher_moves_between_the_twin_urls(self):
        self.assertEqual(SWITCH_NEXT.findall(self.client.get(reverse("faq")).content.decode()), [reverse("faq_en")])
        self.assertEqual(SWITCH_NEXT.findall(self.client.get(reverse("faq_en")).content.decode()), [reverse("faq")])

    def test_switching_language_redirects_once_without_a_loop(self):
        r = self.client.post(reverse("set_language"), {"language": "ar", "next": reverse("faq")})
        self.assertRedirects(r, reverse("faq"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("faq")).status_code, 200)
        r = self.client.post(reverse("set_language"), {"language": "en", "next": reverse("faq_en")})
        self.assertRedirects(r, reverse("faq_en"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("faq_en")).status_code, 200)  # no redirect back

    def test_english_twin_does_not_change_the_arabic_cache_entry(self):
        self.assertIn('lang="en"', self.client.get(reverse("faq_en")).content.decode())
        self.assertIn('lang="ar"', self.client.get(reverse("faq")).content.decode())

    def test_private_and_app_pages_get_no_english_twin_or_hreflang(self):
        for url in ("/en/app/", "/en/accounts/login-or-signup/", "/en/admin/", "/en/profile/", "/en/startups/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
        body = self.client.get(reverse("login_or_signup")).content.decode()
        self.assertEqual(HREFLANG.findall(body), [])
        self.assertIn(f'value="{reverse("login_or_signup")}"', body)  # switcher keeps the page as before

    def test_faq_schema_url_is_the_served_language_url(self):
        for url, lang in ((reverse("faq"), "ar"), (reverse("faq_en"), "en")):
            with self.subTest(url=url):
                schema = faq_schema(self.client.get(url))[0]
                self.assertEqual(schema["inLanguage"], lang)

    def test_sitemap_lists_both_languages_with_alternates_and_is_valid_xml(self):
        r = self.client.get("/sitemap.xml")
        root = ElementTree.fromstring(r.content)
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "x": "http://www.w3.org/1999/xhtml"}
        locs = [u.find("s:loc", ns).text for u in root.findall("s:url", ns)]
        for name in seo.PUBLIC_PAGES:
            self.assertIn(f"https://internest.app{reverse(name)}", locs)
            self.assertIn(f"https://internest.app{reverse(name + '_en')}", locs)
        for url in root.findall("s:url", ns):
            links = url.findall("x:link", ns)
            self.assertEqual([link.get("hreflang") for link in links], ["ar", "en", "x-default"])
        self.assertEqual(len(locs), len(set(locs)))


class LandingCopyAccuracyTests(TestCase):
    """The home page states only what the product does (AI answers quote it)."""

    def test_no_overstated_or_unbacked_claims_in_either_language(self):
        for url in (reverse("landing"), reverse("landing_en")):
            for lang in ("ar", "en"):
                with self.subTest(url=url, lang=lang):
                    self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = lang
                    body = html.unescape(self.client.get(url).content.decode()).lower()
                    for claim in ("proctored", "first paid task", "cairo university", "جامعة القاهرة", "مراقَب",
                                  "مهمة مدفوعة", "affordable", "cheaper"):
                        self.assertNotIn(claim, body)
