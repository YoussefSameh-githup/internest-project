"""Site-wide responsive guard rails are embedded in every page (base layout and the standalone universities page)."""
from django.test import TestCase
from django.urls import reverse


class ResponsiveLayoutTests(TestCase):
    def _assert_guard_rails(self, page):
        self.assertContains(page, 'id="layout-core"', count=1)
        for rule in ("overflow-x: clip", "100dvh", "safe-area-inset-left", "--container: 1400px", "calc(100vw - 24px)"):
            self.assertContains(page, rule)

    def test_base_layout_pages(self):
        for name in ("landing", "privacy", "login"):
            with self.subTest(page=name):
                self._assert_guard_rails(self.client.get(reverse(name)))

    def test_standalone_universities_page(self):
        page = self.client.get(reverse("university_landing"))
        self._assert_guard_rails(page)
        self.assertContains(page, "safe-area-inset-bottom")

    def test_navbar_never_wraps_and_compacts_on_medium_screens(self):
        page = self.client.get(reverse("landing"))
        self.assertContains(page, ".nav__links { flex-wrap: nowrap; min-width: 0; }")
        self.assertContains(page, "white-space: nowrap; }")
        self.assertContains(page, "@media (min-width: 901px) and (max-width: 1199.98px)")


class PhoneUsabilityTests(TestCase):
    """Bugs found on a real phone (2026-12-06): each assertion pins the fix, not the look."""

    @staticmethod
    def _css(name):
        import pathlib

        from django.contrib.staticfiles import finders
        return pathlib.Path(finders.find(f"css/{name}")).read_text(encoding="utf-8")

    def test_in_page_links_stop_below_the_sticky_nav(self):
        css = self._css("styles.css")
        self.assertIn("scroll-padding-top: calc(var(--navbar-height) + 16px)", css)
        # one global offset: per-section scroll-margin would add up with it and overshoot
        self.assertNotIn("scroll-margin-top", css + self._css("landing.css"))
        page = self.client.get(reverse("university_landing"))  # standalone page, own sticky header
        self.assertContains(page, "scroll-padding-top:84px")

    def test_long_block_buttons_wrap_instead_of_overflowing(self):
        css = self._css("styles.css")
        self.assertIn(".btn--block { display: flex; width: 100%; white-space: normal;", css)
        # .card--roomy must come after .card, or .card's padding wins
        self.assertGreater(css.index(".card--roomy {"), css.index("\n.card {"))

    def test_university_demo_works_by_touch_and_shows_every_section(self):
        page = self.client.get(reverse("university_landing")).content.decode()
        self.assertNotIn("mousemove", page)  # touch screens never send it
        self.assertIn('addEventListener("pointerdown"', page)
        self.assertNotIn("hover over the charts.", page)
        self.assertIn("hover over or tap the charts", page)
        self.assertIn(".side{flex-direction:row;flex-wrap:wrap;", page)  # all five tabs visible, no hidden scroll
        self.assertNotIn(".side{flex-direction:row;overflow-x:auto", page)
        # the phone override of the seal comes after its base rule, or it never applies
        self.assertGreater(page.index(".pg .seal{top:58px"), page.index(".seal{position:absolute"))


class EnglishPagesKeepEnglishLinksTests(TestCase):
    """An /en/ visitor (no language cookie, e.g. from search) must not be dropped into Arabic by a nav or footer link."""

    def test_english_pages_link_to_english_twins(self):
        page = self.client.get(reverse("landing_en"))
        for href in ('href="/en/#startups"', 'href="/en/#how-it-works"', 'href="/en/universities/"',
                     'href="/en/privacy/"', 'href="/en/faq/"'):
            self.assertContains(page, href)
        self.assertNotContains(page, 'href="/#startups"')
        self.assertContains(self.client.get(reverse("privacy_en")), 'href="/en/terms/"')
        self.assertContains(self.client.get(reverse("university_landing_en")), 'href="/en/privacy/"')

    def test_arabic_pages_keep_arabic_links(self):
        page = self.client.get(reverse("landing"))
        self.assertContains(page, 'href="/#startups"')
        self.assertNotContains(page, 'href="/en/#startups"')

    def test_arriving_on_the_english_site_keeps_english_on_pages_without_an_en_twin(self):
        first = self.client.get(reverse("landing_en"))
        self.assertEqual(first.cookies["internest_lang"].value, "en")
        self.assertNotIn("internest_lang", self.client.get(reverse("faq_en")).cookies)  # already English: no rewrite
        signup = self.client.get(reverse("login_or_signup"))  # no /en/ URL: the remembered choice decides
        self.assertContains(signup, 'lang="en"')
        self.assertNotIn("internest_lang", self.client.get(reverse("landing")).cookies)  # Arabic URLs never set it
