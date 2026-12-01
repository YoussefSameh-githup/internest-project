"""The employer journey end to end, all free: verification is the only gate, enforced in the backend; honest copy."""
import re
from datetime import timedelta
import shutil
import tempfile

from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone

from internest_core.admin import PartnerInternshipSubmissionAdmin
from internest_core.models import Application, Internship, PartnerInternshipSubmission, PartnerProfile, StudentProfile
from internest_core.tests_applications import ApplicationsBase, _student
from internest_skills.models import Skill, StudentSkill

from .models import ProUpgradeRequest, ScreeningTask, TalentInvitation
from .tests import OPPORTUNITY, OnboardingBase

MEDIA = tempfile.mkdtemp()
URGENCY = re.compile(r"(?i)\b(hurry|only today|limited time|last chance|act now|expires in|ends soon|don'?t miss)\b|آخر فرصة|لفترة محدودة")


def _verified_candidates(n, skill_slug="python"):
    for i in range(n):
        _u, student = _student(f"cand{i}")
        StudentProfile.objects.filter(pk=student.pk).update(talent_pool_visible=True, major=f"Major {i}")
        StudentSkill.objects.create(student=student, skill=Skill.objects.get(slug=skill_slug), source="explicit",
                                    status="verified", score=80 + i, verified_via="challenge")


@override_settings(MEDIA_ROOT=MEDIA)
class FreeJourneyEndToEndTests(OnboardingBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from django.core.management import call_command
        import io

        call_command("seed_skills", stdout=io.StringIO())

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def _journey(self):
        return self.client.get(reverse("partner_dashboard")).context["journey"]

    def _current(self):
        return next(s["key"] for s in self._journey()["steps"] if s["current"])

    def _publish_submissions(self):
        request = RequestFactory().post("/admin/")
        request.user = User.objects.filter(is_superuser=True).first() or User.objects.create_superuser("root2", "r2@x.com", "pw")
        request.session, request._messages = {}, None
        request._messages = FallbackStorage(request)
        PartnerInternshipSubmissionAdmin(PartnerInternshipSubmission, AdminSite()).approve_submissions(
            request, PartnerInternshipSubmission.objects.all())

    def test_register_to_free_hiring(self):
        _verified_candidates(3)
        # 1. Register: the company profile comes first (the dashboard sends there until it exists)
        self.register()
        self.assertRedirects(self.client.get(reverse("partner_dashboard")), reverse("startup_company_profile_edit"),
                             fetch_redirect_response=False)
        # 2. Company profile: live numbers right away, candidates only after verification
        self.submit_profile()
        self.assertEqual(self._current(), "verified")
        self.assertRedirects(self.client.get(reverse("talent_pool")), reverse("talent_pool_preview"), fetch_redirect_response=False)
        preview = self.client.get(reverse("talent_pool_preview"))
        self.assertEqual(preview.context["stats"]["candidates"], 3)
        self.assertNotContains(preview, "Candidate 1")
        self.assertContains(preview, f'href="{reverse("trust")}"')
        # 3. Verified by our team: the full Talent Pool opens, free
        self.approve()
        self.assertEqual(self._current(), "posted")
        pool = self.client.get(reverse("talent_pool"))
        self.assertEqual(pool.status_code, 200)
        self.assertEqual(len(pool.context["page"]), 3)
        # 4. Publish an opportunity (our team reviews it first)
        self.client.post(reverse("partner_submit_internship"), OPPORTUNITY)
        self.assertEqual(self._current(), "published")
        self._publish_submissions()
        self.assertIsNone(self._journey())  # every step done: the strip disappears
        # 5. Invite a candidate to the published opportunity: no payment at any step
        job = Internship.objects.get(partner=self.partner())
        candidate = StudentProfile.objects.filter(talent_pool_visible=True).first()
        self.client.post(reverse("talent_pool_invite", args=[candidate.pk]), {"internship": job.pk})
        self.assertTrue(TalentInvitation.objects.filter(internship=job, student=candidate).exists())
        self.assertFalse(ProUpgradeRequest.objects.exists())
        for url in ("/startups/upgrade/", "/checkout/"):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_journey_strip_is_status_only_and_bilingual(self):
        self.register()
        self.submit_profile()
        page = self.client.get(reverse("partner_dashboard"))
        strip = page.content.decode().split('class="journey', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("<a ", strip)  # actions live in the dashboard cards, once
        self.assertIn('aria-current="step"', strip)
        self.client.cookies["internest_lang"] = "ar"
        self.assertContains(self.client.get(reverse("partner_dashboard")), "طريقك للتوظيف")


class BackendRestrictionTests(ApplicationsBase):
    """An unverified company calling hiring endpoints directly gets nothing: verification is never bypassed."""

    def setUp(self):
        super().setUp()
        self.user, self.student = _student("amr")
        StudentProfile.objects.filter(pk=self.student.pk).update(talent_pool_visible=True)
        StudentSkill.objects.create(student=self.student, skill=Skill.objects.get(slug="python"), source="explicit",
                                    status="verified", score=93, percentile=81, verified_via="challenge")
        self.app = Application.objects.create(internship=self.gig, applicant=self.user)
        PartnerProfile.objects.filter(pk=self.partner.pk).update(is_fully_verified=False)  # e.g. paused after a name change
        self.client.force_login(self.founder)

    def test_hiring_endpoints_refuse_unverified_companies(self):
        preview = reverse("talent_pool_preview")
        self.assertRedirects(self.client.get(reverse("talent_pool")), preview, fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("talent_pool_candidate", args=[self.student.pk])), preview,
                             fetch_redirect_response=False)
        self.client.post(reverse("talent_pool_invite", args=[self.student.pk]), {"internship": self.gig.pk})
        self.assertFalse(TalentInvitation.objects.exists())
        self.client.post(reverse("screening_task_edit", args=[self.gig.pk]), {"title": "T", "instructions": "I", "deliverable": "text",
                                                                              "criteria_text": "A | 1", "pass_mark": 50, "due_days": 3})
        self.assertFalse(ScreeningTask.objects.exists())
        self.assertEqual(self.client.get(reverse("skills_student_report", args=[self.student.pk])).status_code, 403)
        page = self.client.get(reverse("partner_applicant", args=[self.app.pk]))
        self.assertNotContains(page, "93%")
        self.assertNotContains(page, "P81")
        self.assertContains(page, "Exact scores and percentiles appear once our team verifies your company.")

    def test_universities_cannot_reach_company_features(self):
        uni = User.objects.create_user("uni", password="pw")
        PartnerProfile.objects.create(user=uni, company_name="Uni", partner_code="UN1", is_academic=True, is_fully_verified=True)
        self.client.force_login(uni)
        for url in (reverse("talent_pool"), reverse("talent_pool_preview")):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_company_pages_use_no_fake_urgency(self):
        for url in (reverse("talent_pool_preview"), reverse("partner_dashboard"), reverse("trust")):
            html = self.client.get(url).content.decode()
            self.assertIsNone(URGENCY.search(html), url)
            self.assertNotIn("countdown", html.lower(), url)


class JourneyReviewFixTests(ApplicationsBase):
    """Findings of the independent Phase 4 review."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.founder)

    def _close_all(self):
        Internship.objects.filter(partner=self.partner).update(is_active=False)

    def test_closed_opportunity_is_not_described_as_in_review_and_no_loop(self):
        from .journey import next_post_date

        PartnerInternshipSubmission.objects.create(partner=self.partner, title="Used post", description="d", location="Cairo",
                                                   required_majors="any", deadline=self.gig.deadline, status="Approved")
        for job in Internship.objects.filter(partner=self.partner):  # someone applied, so the post is not returned
            Application.objects.create(internship=job, applicant=_student(f"app{job.pk}")[0])
        self._close_all()
        journey = self.client.get(reverse("partner_dashboard")).context["journey"]
        self.assertIn("Your opportunity is closed and this month's post is used.", str(journey["hint"]))
        self.assertNotIn("reviews your opportunity", str(journey["hint"]))
        self.assertGreater(next_post_date(), timezone.localdate())

    def test_unverified_get_no_dead_skill_links(self):
        PartnerProfile.objects.filter(pk=self.partner.pk).update(is_fully_verified=False)
        page = self.client.get(reverse("talent_pool_preview"))
        self.assertNotContains(page, 'href="?skill=')


class FreePostRestoreTests(ApplicationsBase):
    """Owner decision 2026-11-19: closing an opportunity with 0 applicants returns the month's free post, once a month."""

    def setUp(self):
        super().setUp()
        Internship.objects.filter(partner=self.partner).delete()  # fixtures: start the month clean

    def _post_and_publish(self, title):
        PartnerInternshipSubmission.objects.create(partner=self.partner, title=title, description="d", location="Cairo",
                                                   required_majors="any", deadline=timezone.localdate() + timedelta(days=10),
                                                   status="Approved")
        return Internship.objects.create(partner=self.partner, title=title, description="d", location="Cairo", required_majors="any",
                                         deadline=timezone.localdate() + timedelta(days=10))

    def test_closing_with_no_applicants_returns_the_post_once(self):
        from .tiers import monthly_quota_reached, posts_this_month

        first = self._post_and_publish("First")
        self.assertTrue(monthly_quota_reached(self.partner))
        Internship.objects.filter(pk=first.pk).update(is_active=False)
        self.assertEqual(posts_this_month(self.partner), 0)
        self.assertFalse(monthly_quota_reached(self.partner))
        second = self._post_and_publish("Second")
        Internship.objects.filter(pk=second.pk).update(is_active=False)  # closed with no applicants again
        self.assertEqual(posts_this_month(self.partner), 1)  # only one restore a month
        self.assertTrue(monthly_quota_reached(self.partner))

    def test_no_restore_when_someone_applied_or_still_open(self):
        from .tiers import monthly_quota_reached

        job = self._post_and_publish("Real")
        self.assertTrue(monthly_quota_reached(self.partner))  # open: no restore
        user, _st = _student("amr")
        Application.objects.create(internship=job, applicant=user)
        Internship.objects.filter(pk=job.pk).update(is_active=False)
        self.assertTrue(monthly_quota_reached(self.partner))  # closed, but someone applied
