"""Companies use Internest for free: verification by our team is the only gate (company payments were removed).

| Feature                               | Unverified company           | Verified company            |
|---------------------------------------|------------------------------|-----------------------------|
| Opportunity posts                     | Locked (posting gate)        | 1 per month (supply rule)   |
| Applicant skills                      | Verified skill names only    | + scores and percentiles    |
| Shortlist a candidate for interview   | Yes                          | Yes                         |
| Talent Pool search + profile preview  | Numbers only                 | Yes                         |
| Direct invitations (skip 70% gate)    | 0                            | 3 per opportunity           |
| Founders Network posts                | 3 per hour                   | 3 per hour                  |
Nothing can be bought, and no payment page, receipt upload or payment review route exists.
"""
from datetime import timedelta

from django.contrib.auth.models import User
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from internest_core.models import Application, Internship, PartnerInternshipSubmission, PartnerProfile
from internest_core.tests_applications import ApplicationsBase, _student
from internest_lounge.moderation import POSTS_PER_HOUR
from internest_skills.models import EmployerSubscription, Skill, StudentSkill

from .entitlements import covers, has_hiring_access
from .talent import INVITES_PER_OPPORTUNITY
from .tiers import POSTS_PER_MONTH, monthly_quota_reached


class FreeCompanyAccessTests(ApplicationsBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.founder)
        self.student_user, self.student = _student("amr")
        StudentSkill.objects.create(student=self.student, skill=Skill.objects.get(slug="python"), source="explicit",
                                    status=StudentSkill.STATUS_VERIFIED, verified_via=StudentSkill.VIA_CHALLENGE, score=91, percentile=87)
        self.app = Application.objects.create(internship=self.gig, applicant=self.student_user)

    def _unverify(self):
        PartnerProfile.objects.filter(pk=self.partner.pk).update(is_fully_verified=False)

    def _post_once(self):
        PartnerInternshipSubmission.objects.create(partner=self.partner, title="T", description="d", location="Cairo",
                                                   required_majors="any", deadline=timezone.now().date() + timedelta(days=9))

    def test_access_follows_verification_only(self):
        self.assertTrue(has_hiring_access(self.partner))
        self.assertTrue(covers(self.partner, self.gig))
        self.assertTrue(covers(self.partner, self.gig.pk))  # an id works too
        rival_user = User.objects.create_user("rival", password="pw")
        rival = PartnerProfile.objects.create(user=rival_user, company_name="Rival", partner_code="R1", is_fully_verified=True)
        self.assertFalse(covers(rival, self.gig))  # never another company's opportunity
        self._unverify()
        partner = PartnerProfile.objects.get(pk=self.partner.pk)
        self.assertFalse(has_hiring_access(partner))
        self.assertFalse(covers(partner, self.gig))
        uni = PartnerProfile.objects.create(user=User.objects.create_user("uni", password="pw"), company_name="Uni", partner_code="U1",
                                            is_academic=True, is_fully_verified=True)
        self.assertFalse(has_hiring_access(uni))  # universities keep their own flow
        self.assertFalse(has_hiring_access(None))

    def test_one_post_per_month_without_any_upsell(self):
        self.assertEqual(POSTS_PER_MONTH, 1)
        self.assertFalse(monthly_quota_reached(self.partner))
        self._post_once()
        self.assertTrue(monthly_quota_reached(self.partner))
        resp = self.client.get(reverse("partner_submit_internship"), follow=True)
        self.assertRedirects(resp, reverse("partner_dashboard"))
        self.assertContains(resp, "You&#x27;ve used this month&#x27;s opportunity post.")
        for text in ("upsell", "Hiring Pass"):
            self.assertNotContains(resp, text)

    def test_an_old_pro_subscription_grants_nothing_extra(self):
        EmployerSubscription.objects.create(partner=self.partner, plan="pro", valid_until=timezone.now().date() + timedelta(days=90))
        self._post_once()
        self.assertTrue(monthly_quota_reached(PartnerProfile.objects.get(pk=self.partner.pk)))  # same rule for everyone

    def test_verified_company_sees_scores_and_reports_for_free(self):
        page = self.client.get(reverse("partner_applicant", args=[self.app.pk]))
        self.assertContains(page, "91% · P87")
        self.assertContains(page, reverse("skills_student_report", args=[self.student.pk]))
        self.assertEqual(self.client.get(reverse("skills_student_report", args=[self.student.pk])).status_code, 200)
        for text in ("Hiring Pass", "Purchase", "/checkout/"):
            self.assertNotContains(page, text)

    def test_unverified_company_sees_names_only_with_a_verification_note(self):
        self._unverify()
        page = self.client.get(reverse("partner_applicant", args=[self.app.pk]))
        self.assertContains(page, "Python")
        self.assertNotContains(page, "91% · P87")
        self.assertContains(page, "Exact scores and percentiles appear once our team verifies your company.")
        self.assertNotContains(page, reverse("skills_student_report", args=[self.student.pk]))
        report = self.client.get(reverse("skills_student_report", args=[self.student.pk]))
        self.assertContains(report, "opens once our team verifies it", status_code=403)

    def test_shortlist_works_verified_or_not(self):
        self._unverify()
        self.client.post(reverse("partner_applicant_decide", args=[self.app.pk]), {"decision": "shortlist"})
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, Application.STATUS_SHORTLISTED)

    def test_talent_pool_open_when_verified_numbers_only_before(self):
        self.assertEqual(self.client.get(reverse("talent_pool")).status_code, 200)
        self.assertRedirects(self.client.get(reverse("talent_pool_preview")), reverse("talent_pool"), fetch_redirect_response=False)
        self._unverify()
        self.assertRedirects(self.client.get(reverse("talent_pool")), reverse("talent_pool_preview"), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("talent_pool_candidate", args=[self.student.pk])), reverse("talent_pool_preview"),
                             fetch_redirect_response=False)
        preview = self.client.get(reverse("talent_pool_preview"))
        self.assertContains(preview, "The full Talent Pool opens once we verify your company")
        self.assertNotContains(preview, "Hiring Pass")

    def test_invitations_three_per_opportunity_for_verified_companies(self):
        self.assertEqual(INVITES_PER_OPPORTUNITY, 3)
        for name in ("s1", "s2", "s3", "s4"):
            _u, other = _student(name)
            other.talent_pool_visible = True
            other.save(update_fields=["talent_pool_visible"])
            StudentSkill.objects.create(student=other, skill=Skill.objects.get(slug="python"), source="explicit",
                                        status=StudentSkill.STATUS_VERIFIED, score=80)
            self.client.post(reverse("talent_pool_invite", args=[other.pk]), {"internship": self.role.pk})
        self.assertEqual(self.role.talent_invitations.count(), 3)

    def test_unverified_company_cannot_invite(self):
        self._unverify()
        self.student.talent_pool_visible = True
        self.student.save(update_fields=["talent_pool_visible"])
        self.client.post(reverse("talent_pool_invite", args=[self.student.pk]), {"internship": self.role.pk})
        self.assertFalse(self.role.talent_invitations.exists())

    def test_listing_order_has_no_paid_priority(self):
        other_user, _ = _student("viewer")
        EmployerSubscription.objects.create(partner=self.partner, plan="pro")
        rival_user = User.objects.create_user("rival", password="pw")
        rival = PartnerProfile.objects.create(user=rival_user, company_name="Rival", partner_code="R1", is_fully_verified=True)
        newer = Internship.objects.create(partner=rival, title="Newer gig", description="d", location="Cairo", required_majors="any",
                                          deadline=timezone.now().date() + timedelta(days=60))
        self.login_student(other_user)
        page = self.client.get(reverse("list"))
        self.assertEqual(page.context["internships"][0].pk, newer.pk)  # latest deadline first, for everyone
        self.assertNotContains(page, "pro-badge")

    def test_founders_network_limit_is_the_same_for_everyone(self):
        self.assertEqual(POSTS_PER_HOUR, 3)

    def test_no_payment_route_or_page_remains(self):
        for name in ("checkout", "checkout_return", "startup_upgrade", "founding_claim", "founding_feedback", "startup_payment",
                     "startup_payment_receipt", "founder:finance", "founder:payments", "founder:payment_detail"):
            with self.assertRaises(NoReverseMatch, msg=name):
                reverse(name)
        staff = User.objects.create_superuser("boss", "boss@example.com", "pw")
        for client_user in (self.founder, staff):
            self.client.force_login(client_user)
            for url in ("/checkout/", "/checkout/1/success/", "/startups/upgrade/", "/startups/founding/claim/",
                        "/startups/founding/feedback/", "/startups/payments/1/", "/startups/payments/1/receipts/1/",
                        "/founder/finance/", "/founder/payments/", "/founder/payments/1/"):
                self.assertEqual(self.client.get(url).status_code, 404, url)
        self.client.force_login(self.founder)
        dashboard = self.client.get(reverse("partner_dashboard"))
        for text in ("Hiring Pass", "upsell", "/checkout/", "/startups/upgrade/"):
            self.assertNotContains(dashboard, text)

    def test_old_payment_receipts_are_staff_only(self):
        self.assertEqual(self.client.get("/media/payment_proofs/old.png").status_code, 404)  # the company itself: never


# ---------------------------------------------------------------- courses → certificates → verified skills

from internest_core.models import (  # noqa: E402
    GamificationTask, PartnerCourseSubmission, StudentEnrollment, StudentProfile, StudentTaskRecord, TaskAnswer, TaskQuestion,
)


class CourseVerificationTests(ApplicationsBase):
    """Enroll (POST) → the course's partner confirms completion → certificate + skill Verified (accredited partners)."""

    def setUp(self):
        super().setUp()
        self.python = Skill.objects.get(slug="python")
        self.course = PartnerCourseSubmission.objects.create(partner=self.partner, title="Python Bootcamp", description="d", price=500,
                                                             instructor_name="Dr X", status="Approved", skill=self.python)
        self.student_user, self.student = _student("mona")

    def _enroll(self, paid=True):
        """Check out the paid course; `paid` = staff then confirm the payment (the seat is reserved until then)."""
        from internest_core.courses import confirm_payment

        self.login_student(self.student_user)
        self.client.post(reverse("course_checkout", args=[self.course.pk]), {"confirm_purchase": "1"})
        enrollment = StudentEnrollment.objects.get(student=self.student, course=self.course)
        if paid:
            confirm_payment(enrollment)
            enrollment.refresh_from_db()
        return enrollment

    def _complete_as_partner(self, enrollment):
        self.client.force_login(self.founder)
        return self.client.post(reverse("partner_course_complete", args=[enrollment.pk]))

    def test_enrolling_does_not_verify_anything(self):
        enrollment = self._enroll()
        self.assertEqual(enrollment.status, StudentEnrollment.STATUS_ENROLLED)
        self.assertFalse(StudentSkill.objects.filter(student=self.student, status=StudentSkill.STATUS_VERIFIED).exists())
        page = self.client.get(reverse("course_list"))
        self.assertContains(page, "In progress")
        self.assertContains(page, "Verifies Python")

    def test_partner_confirmation_issues_certificate_and_verifies_skill(self):
        enrollment = self._enroll()
        self._complete_as_partner(enrollment)
        enrollment.refresh_from_db()
        self.assertTrue(enrollment.is_completed)
        self.assertIsNotNone(enrollment.completed_at)
        ss = StudentSkill.objects.get(student=self.student, skill=self.python)
        self.assertEqual((ss.status, ss.verified_via), (StudentSkill.STATUS_VERIFIED, StudentSkill.VIA_COURSE))
        cert = self.client.get(reverse("course_certificate", args=[enrollment.certificate_id]))
        for text in ("Certificate of completion", "Python Bootcamp", "Issued by NileCode", "Accredited Internest partner", "Verified skill: Python"):
            self.assertContains(cert, text)
        self.login_student(self.student_user)
        self.assertContains(self.client.get(reverse("course_list")), reverse("course_certificate", args=[enrollment.certificate_id]))

    def test_unaccredited_partner_certificate_without_auto_verification(self):
        PartnerProfile.objects.filter(pk=self.partner.pk).update(is_fully_verified=False)
        enrollment = self._enroll()
        self._complete_as_partner(enrollment)
        enrollment.refresh_from_db()
        self.assertTrue(enrollment.is_completed)
        self.assertFalse(StudentSkill.objects.filter(student=self.student, skill=self.python, status=StudentSkill.STATUS_VERIFIED).exists())
        self.assertNotContains(self.client.get(reverse("course_certificate", args=[enrollment.certificate_id])), "Accredited Internest partner")

    def test_completion_is_idempotent_and_keeps_challenge_verification(self):
        StudentSkill.objects.create(student=self.student, skill=self.python, source="explicit", status=StudentSkill.STATUS_VERIFIED,
                                    verified_via=StudentSkill.VIA_CHALLENGE, score=95)
        enrollment = self._enroll()
        self._complete_as_partner(enrollment)
        self._complete_as_partner(enrollment)
        ss = StudentSkill.objects.get(student=self.student, skill=self.python)
        self.assertEqual((ss.verified_via, ss.score), (StudentSkill.VIA_CHALLENGE, 95))

    def test_admin_can_mark_completed(self):
        enrollment = self._enroll()
        self.client.force_login(User.objects.create_superuser("boss", "boss@example.com", "pw"))
        self.client.post(reverse("admin:internest_core_studentenrollment_changelist"),
                         {"action": "mark_completed", "_selected_action": [enrollment.pk]})
        enrollment.refresh_from_db()
        self.assertTrue(enrollment.is_completed)
        self.assertEqual(StudentSkill.objects.get(student=self.student, skill=self.python).verified_via, StudentSkill.VIA_COURSE)

    def test_partner_dashboard_lists_course_students(self):
        enrollment = self._enroll()
        self.client.force_login(self.founder)
        page = self.client.get(reverse("partner_dashboard_section", args=["courses"]))
        self.assertContains(page, "Confirm completion")
        self.assertContains(page, reverse("partner_course_complete", args=[enrollment.pk]))


class LegacyMechanicsRemovedTests(ApplicationsBase):
    """No Golden List, no points: ranking is verified skills and percentiles; practice tasks store mastery."""

    def test_models_no_longer_have_points_or_golden_list(self):
        from django.apps import apps
        self.assertNotIn("gamification_score", {f.name for f in StudentProfile._meta.get_fields()})
        self.assertNotIn("points_awarded", {f.name for f in PartnerCourseSubmission._meta.get_fields()})
        self.assertNotIn("points_awarded", {f.name for f in GamificationTask._meta.get_fields()})
        self.assertNotIn("goldenliststudent", [m._meta.model_name for m in apps.get_models()])

    def test_hub_shows_certificates_not_points(self):
        user, _profile = _student("amr")
        self.login_student(user)
        page = self.client.get(reverse("course_list"))
        self.assertIn("certificates", page.context["hub_stats"])
        self.assertNotIn("points", page.context["hub_stats"])
        self.assertNotContains(page, "Golden List")

    def test_practice_task_stores_mastery_and_result_reads_it(self):
        user, profile = _student("amr")
        task = GamificationTask.objects.create(title="SQL basics", description="d")
        answers = []
        for i in range(4):
            q = TaskQuestion.objects.create(task=task, text=f"Q{i}")
            right = TaskAnswer.objects.create(question=q, text="right", is_correct=True)
            wrong = TaskAnswer.objects.create(question=q, text="wrong", is_correct=False)
            answers.append((q, right if i < 3 else wrong))
        self.login_student(user)
        resp = self.client.post(reverse("take_task", args=[task.pk]), {f"question_{q.pk}": a.pk for q, a in answers})
        self.assertRedirects(resp, reverse("task_result", args=[task.pk]), fetch_redirect_response=False)
        record = StudentTaskRecord.objects.get(student=profile, task=task)
        self.assertEqual((record.correct, record.total, record.mastery), (3, 4, 75))
        page = self.client.get(reverse("task_result", args=[task.pk]))
        self.assertContains(page, "75%")
        self.assertContains(page, "3 of 4 correct")
        self.assertNotContains(page, "points")


# ---------------------------------------------------------------- skill challenges: AI first, 48 h retake, fresh questions
import json  # noqa: E402
from unittest import mock  # noqa: E402

from django.test import override_settings  # noqa: E402
from django.utils import translation  # noqa: E402

from internest_skills import challenge as engine  # noqa: E402
from internest_skills.models import ChallengeAttempt, ChallengeItem, SubSkill  # noqa: E402
from internest_skills.quizgen import quiz_item_ids_for  # noqa: E402
from internest_skills.tests import Base as SkillsBase, _llm_reply  # noqa: E402

CHAT = "openai.resources.chat.completions.Completions.create"


def fake_quiz(prefix, n=10):
    return _llm_reply(json.dumps({"q": [
        {"s": "Ratio analysis", "d": "emh"[i % 3], "t": f"{prefix} topic {i}", "p": f"{prefix}: scenario question number {i} about ratios?",
         "k": "", "c": ["Option A", "Option B", "Option C", "Option D"], "a": 1} for i in range(n)]}))


@override_settings(AGENTROUTER_API_KEY="test-key", AGENTROUTER_BASE_URL="https://llm.test/v1")
class AIChallengeTests(SkillsBase):
    def setUp(self):
        super().setUp()
        self.ss = self._claim()
        self.client.force_login(self.student_user)

    def _start(self, reply):
        with mock.patch(CHAT, return_value=reply) as create:
            resp = self.client.post(reverse("skills_challenge_start", args=[self.ss.pk]))
        return resp, create

    def _fail(self, attempt):
        engine.terminate(attempt, "test")  # a failed / terminated attempt starts the cooldown
        self.ss.refresh_from_db()

    def test_ai_generates_first_for_any_skill(self):
        resp, create = self._start(fake_quiz("round1"))
        attempt = ChallengeAttempt.objects.get(student_skill=self.ss)
        self.assertRedirects(resp, reverse("skills_challenge", args=[attempt.token]), fetch_redirect_response=False)
        self.assertEqual(create.call_count, 1)  # the AI was asked first, before the saved bank
        prompts = set(ChallengeItem.objects.filter(id__in=attempt.item_ids[:-1]).values_list("prompt", flat=True))
        self.assertTrue(all(p.startswith("round1:") for p in prompts))
        self.assertEqual(ChallengeItem.objects.get(pk=attempt.item_ids[-1]).kind, ChallengeItem.KIND_PRACTICAL)  # practical task last
        messages = create.call_args.kwargs["messages"]
        self.assertIn("NON-TECHNICAL", messages[0]["content"])        # scenario style adapts to the skill
        self.assertIn("Skill: Financial Analysis", messages[1]["content"])
        self.assertIn("Also known as:", messages[1]["content"])

    def test_saved_bank_only_when_ai_fails(self):
        saved = set(self.skill.items.values_list("id", flat=True))
        with mock.patch(CHAT, side_effect=TimeoutError("rate limited")):
            ids = quiz_item_ids_for(self.skill, self.ss)
        self.assertTrue(ids and set(ids) <= saved)

    def test_retake_blocked_for_48_hours_with_countdown(self):
        self._start(fake_quiz("round1"))
        self._fail(ChallengeAttempt.objects.get(student_skill=self.ss))
        self.assertAlmostEqual(self.ss.cooldown_seconds_remaining, 48 * 3600, delta=60)
        resp, create = self._start(fake_quiz("round2"))
        self.assertRedirects(resp, reverse("skills_hub"), fetch_redirect_response=False)
        self.assertEqual(create.call_count, 0)  # no AI call while cooling down
        self.assertEqual(ChallengeAttempt.objects.filter(student_skill=self.ss).count(), 1)
        page = self.client.get(reverse("skills_hub"))
        self.assertContains(page, "You can retake this skill test in 48 hours")
        self.client.cookies["internest_lang"] = "ar"
        translation.activate("ar")
        self.assertContains(self.client.get(reverse("skills_hub")), "يمكنك إعادة اختبار هذه المهارة بعد 48 ساعة")

    def test_retake_after_48_hours_gets_fresh_ai_questions(self):
        self._start(fake_quiz("round1"))
        first = ChallengeAttempt.objects.get(student_skill=self.ss)
        self._fail(first)
        StudentSkill.objects.filter(pk=self.ss.pk).update(cooldown_until=timezone.now() - timedelta(minutes=1))
        # The model repeats two old questions; they must be dropped, and it must be told what to avoid.
        repeat = json.loads(fake_quiz("round1", 2).choices[0].message.content)["q"]
        fresh = json.loads(fake_quiz("round2", 10).choices[0].message.content)["q"]
        resp, create = self._start(_llm_reply(json.dumps({"q": repeat + fresh})))
        second = ChallengeAttempt.objects.exclude(pk=first.pk).get(student_skill=self.ss)
        self.assertRedirects(resp, reverse("skills_challenge", args=[second.token]), fetch_redirect_response=False)
        # Fresh timed questions; the skill has a single practical task, so that one repeats (documented limitation).
        self.assertFalse(set(first.item_ids[:-1]) & set(second.item_ids[:-1]))
        prompts = ChallengeItem.objects.filter(id__in=second.item_ids[:-1]).values_list("prompt", flat=True)
        self.assertTrue(all(p.startswith("round2:") for p in prompts))
        sent = create.call_args.kwargs["messages"][1]["content"]
        self.assertIn("already answered", sent)
        self.assertIn("round1: scenario question number 0", sent)

    def test_retake_fallback_prefers_unseen_saved_questions(self):
        sub = SubSkill.objects.filter(skill=self.skill).first()
        for i in range(10):
            ChallengeItem.objects.create(skill=self.skill, sub_skill=sub, kind=ChallengeItem.KIND_MCQ, prompt=f"Extra bank question {i}?",
                                         choices=["a", "b", "c", "d"], correct_index=0)
        with mock.patch(CHAT, side_effect=TimeoutError("down")):
            self.client.post(reverse("skills_challenge_start", args=[self.ss.pk]))
            first = ChallengeAttempt.objects.get(student_skill=self.ss)
            self._fail(first)
            StudentSkill.objects.filter(pk=self.ss.pk).update(cooldown_until=timezone.now() - timedelta(minutes=1))
            self.client.post(reverse("skills_challenge_start", args=[self.ss.pk]))
        second = ChallengeAttempt.objects.exclude(pk=first.pk).get(student_skill=self.ss)
        self.assertFalse(set(first.item_ids[:-1]) & set(second.item_ids[:-1]))  # the single practical task repeats


# ---------------------------------------------------------------- opportunity expiry
class OpportunityExpiryTests(ApplicationsBase):
    """Open = active and the deadline day not over (Cairo). Expired posts vanish from every student list."""

    def setUp(self):
        super().setUp()
        self.student_user, self.student = _student("viewer")
        today = timezone.localdate()
        self.future = Internship.objects.create(partner=self.partner, title="Future gig", description="d", location="Cairo",
                                                required_majors="any", deadline=today + timedelta(days=5))
        self.last_day = Internship.objects.create(partner=self.partner, title="Last day gig", description="d", location="Cairo",
                                                  required_majors="any", deadline=today)
        # "Just expired": the deadline is a date, so the instant after its last day ends (yesterday's deadline).
        self.expired = Internship.objects.create(partner=self.partner, title="Expired gig", description="d", location="Cairo",
                                                 required_majors="any", deadline=today - timedelta(days=1))
        self.closed = Internship.objects.create(partner=self.partner, title="Closed gig", description="d", location="Cairo",
                                                required_majors="any", deadline=today + timedelta(days=5), is_active=False)

    def test_queryset_and_status(self):
        open_ids = set(Internship.objects.open().values_list("pk", flat=True))
        self.assertIn(self.future.pk, open_ids)
        self.assertIn(self.last_day.pk, open_ids)  # open until the end of its deadline day
        self.assertNotIn(self.expired.pk, open_ids)
        self.assertNotIn(self.closed.pk, open_ids)
        self.assertEqual((self.future.status, self.expired.status, self.closed.status), ("open", "expired", "closed"))
        self.assertEqual(list(Internship.objects.expired()), [self.expired])

    def test_student_listing_hides_expired(self):
        self.login_student(self.student_user)
        titles = [i.title for i in self.client.get(reverse("list")).context["internships"]]
        self.assertIn("Future gig", titles)
        self.assertIn("Last day gig", titles)
        self.assertNotIn("Expired gig", titles)
        self.assertNotIn("Closed gig", titles)

    def test_direct_link_shows_deadline_closed_without_the_form(self):
        self.login_student(self.student_user)
        page = self.client.get(reverse("internship_detail", args=[self.expired.pk]))
        self.assertContains(page, "Deadline closed")
        self.assertContains(page, "data-deadline-closed")
        self.assertNotContains(page, reverse("apply", args=[self.expired.pk]))

    def test_applying_to_an_expired_post_is_refused(self):
        self.login_student(self.student_user)
        resp = self.client.post(reverse("apply", args=[self.expired.pk]), {"contact_consent": "on"})
        self.assertRedirects(resp, reverse("internship_detail", args=[self.expired.pk]), fetch_redirect_response=False)
        self.assertFalse(Application.objects.filter(internship=self.expired).exists())

    def test_admin_can_filter_expired(self):
        self.client.force_login(User.objects.create_superuser("boss", "boss@example.com", "pw"))
        page = self.client.get(reverse("admin:internest_core_internship_changelist"), {"status": "expired"})
        self.assertContains(page, "Expired gig")
        self.assertNotContains(page, "Future gig")


# ---------------------------------------------------------------- "Other" country / industry
from internest_startups.tests import OnboardingBase  # noqa: E402


class CompanyCountryTests(OnboardingBase):
    def _profile(self, **overrides):
        self.register()
        resp = self.submit_profile(**overrides)
        return resp, self.partner()

    def test_other_country_saved(self):
        _resp, partner = self._profile(country_of_registration="XX", custom_country="  Kosovo <b>Rep</b>  ")
        self.assertEqual((partner.country_of_registration, partner.custom_country), ("XX", "Kosovo bRep/b"))

    def test_other_requires_a_name_and_listed_country_clears_it(self):
        resp, _partner = self._profile(country_of_registration="XX", custom_country="")
        self.assertContains(resp, "Type your country of registration.")
        self.submit_profile(country_of_registration="XX", custom_country="Monaco")
        self.submit_profile(country_of_registration="US", custom_country="Monaco")
        self.assertEqual(self.partner().custom_country, "")

    def test_no_pricing_question_is_asked(self):
        self.register()
        page = self.client.get(reverse("startup_company_profile_edit"))
        self.assertNotContains(page, "custom_country_in_europe")
        self.assertNotContains(page, "pricing currency")

    def test_other_industry(self):
        from internest_startups.models import CompanyProfile
        resp, _partner = self._profile(industry="other", custom_industry="")
        self.assertContains(resp, "Type your company&#x27;s industry.")
        self.submit_profile(industry="other", custom_industry="Agri-tech")
        self.assertEqual(CompanyProfile.objects.get(partner=self.partner()).custom_industry, "Agri-tech")
        self.submit_profile(industry="software", custom_industry="Agri-tech")
        self.assertEqual(CompanyProfile.objects.get(partner=self.partner()).custom_industry, "")

    def test_form_has_the_toggled_inputs(self):
        self.register()
        page = self.client.get(reverse("startup_company_profile_edit"))
        self.assertContains(page, 'data-other-of="country_of_registration"')
        self.assertContains(page, 'data-other-of="industry"')
        self.assertContains(page, '<option value="XX"')
        self.assertContains(page, '<option value="other"')
