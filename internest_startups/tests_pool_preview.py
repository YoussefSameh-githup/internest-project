"""One verified-candidate rule (H-1); live pool numbers for companies we have not verified yet; free full search after."""
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from internest_core.models import PartnerProfile, StudentProfile
from internest_core.tests_applications import ApplicationsBase, _student
from internest_skills.models import Skill, StudentSkill
from internest_skills.verification import is_pool_eligible, pool_candidates, pool_stats

PREVIEW = reverse("talent_pool_preview")


def _skill(student, slug, status=StudentSkill.STATUS_VERIFIED, score=90, via=StudentSkill.VIA_CHALLENGE):
    return StudentSkill.objects.create(student=student, skill=Skill.objects.get(slug=slug), source="explicit", status=status,
                                       score=score, verified_via=via if status == StudentSkill.STATUS_VERIFIED else "")


def _candidate(username, opted_in=True, **fields):
    user, profile = _student(username)
    StudentProfile.objects.filter(pk=profile.pk).update(talent_pool_visible=opted_in, **fields)
    profile.refresh_from_db()
    return user, profile


class VerifiedRuleTests(ApplicationsBase):
    """The rule every count, search and preview uses."""

    def setUp(self):
        super().setUp()
        _u, self.passed = _candidate("passed")
        _skill(self.passed, "python", score=72)
        _u, self.cert = _candidate("cert")
        _skill(self.cert, "excel", score=None, via=StudentSkill.VIA_CERTIFICATE)  # reviewed certificate: no score, still verified
        _u, self.lag = _candidate("lag")
        _skill(self.lag, "python", status=StudentSkill.STATUS_LAG, score=96)  # high score, weak sub-skill: failed
        _u, self.claimed = _candidate("claimed")
        _skill(self.claimed, "python", status=StudentSkill.STATUS_CLAIMED, score=88)
        _u, self.hidden = _candidate("hidden", opted_in=False)
        _skill(self.hidden, "python")
        gone_user, self.gone = _candidate("gone")
        _skill(self.gone, "python")
        User.objects.filter(pk=gone_user.pk).update(is_active=False)

    def test_only_verified_opted_in_active_students_count(self):
        self.assertEqual(set(pool_candidates()), {self.passed, self.cert})

    def test_high_score_without_verification_is_not_eligible(self):
        self.assertTrue(is_pool_eligible(self.passed))
        self.assertTrue(is_pool_eligible(self.hidden))  # eligible; opt-in is a separate, visible choice
        self.assertFalse(is_pool_eligible(self.lag))
        self.assertFalse(is_pool_eligible(self.claimed))
        self.assertFalse(is_pool_eligible(self.gone))

    def test_stats_are_exact(self):
        stats = pool_stats()
        self.assertEqual(stats["candidates"], 2)
        self.assertEqual(stats["verified_skills"], 2)
        self.assertEqual({r["name"]: r["candidates"] for r in stats["per_skill"]}, {"Python": 1, "Excel": 1})
        self.assertEqual({m["via"]: m["skills"] for m in stats["per_method"]},
                         {StudentSkill.VIA_CHALLENGE: 1, StudentSkill.VIA_CERTIFICATE: 1})

    def test_candidate_with_two_skills_is_one_candidate(self):
        _skill(self.passed, "excel")
        stats = pool_stats()
        self.assertEqual(stats["candidates"], 2)
        self.assertEqual(stats["verified_skills"], 3)
        self.assertEqual({r["name"]: r["candidates"] for r in stats["per_skill"]}, {"Python": 1, "Excel": 2})

    def test_empty_pool_reports_zero(self):
        StudentSkill.objects.all().delete()
        self.assertEqual(pool_stats(), {"candidates": 0, "verified_skills": 0, "per_skill": [], "per_method": []})


class PreviewPageTests(ApplicationsBase):
    """The preview is what a company sees before our team verifies it: live numbers, never a candidate."""

    def setUp(self):
        super().setUp()
        self.amr_user, self.amr = _candidate("amr", university="Zewail Secret Uni", major="Computer Science",
                                             phone_number="01099887766", bio="Private bio text", portfolio_url="https://amr.dev")
        _skill(self.amr, "python", score=95)
        _u, self.sara = _candidate("sara", major="Finance")
        _skill(self.sara, "financial-analysis", score=81)
        _u, self.lag = _candidate("lagonly", major="Accounting")
        _skill(self.lag, "excel", status=StudentSkill.STATUS_LAG, score=99)
        PartnerProfile.objects.filter(pk=self.partner.pk).update(is_fully_verified=False)

    def _verify(self):
        PartnerProfile.objects.filter(pk=self.partner.pk).update(is_fully_verified=True)

    def test_unverified_company_sees_real_numbers_only(self):
        self.client.force_login(self.founder)
        resp = self.client.get(PREVIEW)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["stats"]["candidates"], 2)
        self.assertNotIn("previews", resp.context)
        self.assertContains(resp, "<strong>2</strong>", html=False)
        self.assertContains(resp, "The full Talent Pool opens once we verify your company")
        for text in ("Candidate 1", "Computer Science", "Hiring Pass", "Purchase"):
            self.assertNotContains(resp, text)

    def test_preview_never_leaks_identity_or_ids(self):
        self.client.force_login(self.founder)
        html = self.client.get(PREVIEW).content.decode()
        start = html.index('class="section pool-preview"')
        page = html[start:html.index("</section>", html.index("pool-preview__cta"))]  # the page body, not the navbar
        for secret in ("Amr", "amr", "amr@uni.edu", "01099887766", "Zewail Secret Uni", "Private bio text", "amr.dev",
                       "Sara", "sara", "/candidate/", "/media/", "95%"):
            self.assertNotIn(secret, page)
        for pk in (self.amr.pk, self.sara.pk, self.amr_user.pk):
            self.assertNotRegex(page, rf'(?:=|/|"){pk}(?:"|/|&)')  # no id in any attribute or link

    def test_inactive_hidden_and_failed_students_are_not_counted(self):
        _u, hidden = _candidate("hiddenx", opted_in=False, major="Hidden Major")
        _skill(hidden, "python")
        gone_user, gone = _candidate("gonex", major="Gone Major")
        _skill(gone, "python")
        User.objects.filter(pk=gone_user.pk).update(is_active=False)
        self.client.force_login(self.founder)
        self.assertEqual(self.client.get(PREVIEW).context["stats"]["candidates"], 2)

    def test_unicode_digits_do_not_crash(self):
        self.client.force_login(self.founder)
        for junk in ("²", "١", "１", "9" * 30, " 5 "):
            self.assertEqual(self.client.get(PREVIEW, {"skill": junk}).status_code, 200)
        self._verify()
        for junk in ("²", "١", "１", "9" * 30):
            self.assertEqual(self.client.get(reverse("talent_pool"), {"skill": junk, "min_score": junk}).status_code, 200)

    def test_unverified_get_no_skill_filter_links(self):
        for name in ("py2", "py3"):
            _u, p = _candidate(name, major="Data Science")
            _skill(p, "python", score=75)
        self.client.force_login(self.founder)
        resp = self.client.get(PREVIEW)
        self.assertNotContains(resp, 'href="?skill=')
        self.assertContains(resp, "Python")

    def test_verified_goes_to_full_search_and_unverified_is_sent_to_preview(self):
        self.client.force_login(self.founder)
        self.assertRedirects(self.client.get(reverse("talent_pool")), PREVIEW)
        self._verify()
        self.assertRedirects(self.client.get(PREVIEW), reverse("talent_pool"))
        python = Skill.objects.get(slug="python").pk
        self.assertRedirects(self.client.get(PREVIEW, {"skill": python}), reverse("talent_pool") + f"?skill={python}")

    def test_search_ignores_failed_skill_of_a_verified_candidate(self):
        _skill(self.sara, "excel", status=StudentSkill.STATUS_LAG, score=99)
        self._verify()
        self.client.force_login(self.founder)
        resp = self.client.get(reverse("talent_pool"))
        sara = next(c for c in resp.context["page"] if c.pk == self.sara.pk)
        self.assertEqual([s.skill.slug for s in sara.pool_skills], ["financial-analysis"])
        self.assertEqual(sara.best_score, 81)
        names = {c.pk for c in self.client.get(reverse("talent_pool"), {"min_score": "90"}).context["page"]}
        self.assertEqual(names, {self.amr.pk})  # Sara's 99 is a failed attempt, not a verified score
        self.assertNotIn(self.sara.pk, {c.pk for c in self.client.get(reverse("talent_pool"), {"q": "excel"}).context["page"]})

    def test_students_universities_and_anonymous_are_refused(self):
        self.login_student(self.amr_user)
        self.assertEqual(self.client.get(PREVIEW).status_code, 404)
        uni_user = User.objects.create_user("uni", password="pw")
        PartnerProfile.objects.create(user=uni_user, company_name="Some University", partner_code="U1", is_academic=True)
        self.client.force_login(uni_user)
        self.assertEqual(self.client.get(PREVIEW).status_code, 404)
        self.client.logout()
        resp = self.client.get(PREVIEW)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("login", resp["Location"])

    def test_empty_pool_is_honest(self):
        StudentSkill.objects.all().delete()
        self.client.force_login(self.founder)
        resp = self.client.get(PREVIEW)
        self.assertContains(resp, "No verified candidates yet.")
        self.assertContains(resp, "<strong>0</strong>", html=False)

    def test_dashboard_links_to_preview_then_to_the_full_pool(self):
        self.client.force_login(self.founder)
        self.assertContains(self.client.get(reverse("partner_dashboard")), f'href="{PREVIEW}"')
        self._verify()
        dashboard = self.client.get(reverse("partner_dashboard"))
        self.assertContains(dashboard, f'href="{reverse("talent_pool")}"')
        self.assertNotContains(dashboard, f'href="{PREVIEW}"')

    def test_arabic(self):
        self.client.force_login(self.founder)
        self.client.cookies["internest_lang"] = "ar"
        self.assertContains(self.client.get(PREVIEW), "معاينة قاعدة المواهب")

    def test_query_count_does_not_grow_with_candidates(self):
        self.client.force_login(self.founder)
        self.client.get(PREVIEW)  # warm per-session caches
        with CaptureQueriesContext(connection) as small:
            self.client.get(PREVIEW)
        for i in range(4):
            _u, p = _candidate(f"more{i}")
            _skill(p, "python")
            _skill(p, "excel")
        with CaptureQueriesContext(connection) as big:
            self.client.get(PREVIEW)
        self.assertEqual(len(big), len(small))
