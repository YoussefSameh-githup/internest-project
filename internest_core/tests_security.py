"""Security audit regressions: private verification evidence, rate limits, and ownership (IDOR) checks."""
import os
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from internest_skills.certificates import submit_certificate
from internest_skills.models import SkillCertificate, StudentFreelanceGig, StudentSkill
from internest_skills.tests import Base
from internest_startups.models import ProUpgradeRequest

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class PrivateEvidenceTests(Base):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.cert = submit_certificate(self.student, self.skill, "Cert", file=SimpleUploadedFile("c.pdf", b"%PDF-1.4 x", "application/pdf"))
        self.gig = StudentFreelanceGig.objects.create(student=self.student, platform="khamsat", link="https://khamsat.com/x/1",
                                                      raw_text="x", project_title="P",
                                                      proof=SimpleUploadedFile("p.png", b"\x89PNG\r\n\x1a\n0000", "image/png"))
        self.urls = [reverse("serve_media", args=[self.cert.file.name]), reverse("serve_media", args=[self.gig.proof.name])]

    def _status(self, user=None):
        self.client.logout()
        if user:
            self.client.force_login(user)
        return [self.client.get(u).status_code for u in self.urls]

    def test_only_owner_and_staff_can_open_certificates_and_proofs(self):
        self.assertEqual(self._status(), [302, 302])                   # anonymous → login
        self.assertEqual(self._status(self.other_user), [404, 404])    # another student
        self.assertEqual(self._status(self.pro_user), [404, 404])      # a company
        self.assertEqual(self._status(self.student_user), [200, 200])  # owner
        staff = User.objects.create_user("staffer", password="pw", is_staff=True)
        self.assertEqual(self._status(staff), [200, 200])

    def test_path_traversal_is_blocked(self):
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get("/media/../manage.py").status_code, 404)
        self.assertEqual(self.client.get("/media/skill_certificates/..%2F..%2Fmanage.py").status_code, 404)

    def test_dot_segments_cannot_bypass_private_folder_rules(self):
        """Audit C-1: "./" or "x/../" before a private folder used to skip the access rule and serve the file."""
        cv_name = "cvs/__private_cv__.pdf"
        os.makedirs(os.path.join(MEDIA, "cvs"), exist_ok=True)
        with open(os.path.join(MEDIA, "cvs", "__private_cv__.pdf"), "wb") as fh:
            fh.write(b"%PDF-1.4 private")
        private = [cv_name, self.cert.file.name, self.gig.proof.name]
        tricks = ["./{}", "x/../{}", "{0}/../{0}", ".//{}", "{}/."]
        for user in (self.other_user, self.pro_user):
            self.client.force_login(user)
            for name in private:
                for trick in tricks:
                    url = "/media/" + trick.format(name)
                    resp = self.client.get(url)
                    self.assertEqual(resp.status_code, 404, f"{user.username} reached {url}")
        self.client.force_login(self.student_user)  # the owner still gets the plain URL
        self.assertEqual(self.client.get("/media/" + self.cert.file.name).status_code, 200)
        self.assertEqual(self.client.get("/media/./" + self.cert.file.name).status_code, 404)  # no dot paths, even for owners

    def test_folder_aliases_cannot_bypass_rules(self):
        """Windows resolves "folder.", "folder " and 8.3 short names to the real folder; the served path must match."""
        self.client.force_login(self.other_user)
        folder, _, rest = self.cert.file.name.partition("/")
        for alias in (f"{folder}.", f"{folder}...", f"{folder}%20", f"{folder}.%20", "SKILL_~1", "skill_~1"):
            url = f"/media/{alias}/{rest}"
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get("/media/" + self.cert.file.name).status_code, 200)  # owner: exact path still works

    def test_owner_keeps_access_to_arabic_dotted_cv_name(self):
        name = "cvs/سيرة_ذاتية.final..v2.pdf"
        os.makedirs(os.path.join(MEDIA, "cvs"), exist_ok=True)
        with open(os.path.join(MEDIA, *name.split("/")), "wb") as fh:
            fh.write(b"%PDF-1.4 mine")
        self.student.cv_file = name
        self.student.save(update_fields=["cv_file"])
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get(reverse("serve_media", args=[name])).status_code, 200)
        self.assertEqual(self.client.get(self.student.cv_file.url).status_code, 200)  # percent-encoded FileField URL
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(reverse("serve_media", args=[name])).status_code, 404)

    def test_folder_case_cannot_bypass_rules(self):
        self.client.force_login(self.other_user)
        upper = self.cert.file.name.replace("skill_certificates/", "SKILL_CERTIFICATES/", 1)
        self.assertEqual(self.client.get("/media/" + upper).status_code, 404)


@override_settings(RATELIMIT_ENABLED=True)
class RateLimitTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_login_is_limited_per_ip_with_a_clean_429(self):
        for _ in range(10):
            self.assertEqual(self.client.post(reverse("login"), {"username": "stud", "password": "wrong"}).status_code, 200)
        blocked = self.client.post(reverse("login"), {"username": "stud", "password": "wrong"})
        self.assertEqual(blocked.status_code, 429)
        self.assertContains(blocked, "Too many attempts", status_code=429)
        self.assertNotContains(blocked, "Traceback", status_code=429)
        other_ip = self.client.post(reverse("login"), {"username": "stud", "password": "wrong"}, REMOTE_ADDR="10.0.0.9")
        self.assertEqual(other_ip.status_code, 200)

    def test_spoofed_forwarded_for_does_not_reset_the_limit(self):
        for i in range(10):
            self.client.post(reverse("login"), {"username": "x", "password": "y"}, HTTP_X_FORWARDED_FOR=f"1.2.3.{i}")
        self.assertEqual(self.client.post(reverse("login"), {}, HTTP_X_FORWARDED_FOR="9.9.9.9").status_code, 429)

    def test_password_reset_and_signup_limits(self):
        for _ in range(5):
            self.client.post(reverse("password_reset"), {"email": "a@example.com"})
        self.assertEqual(self.client.post(reverse("password_reset"), {"email": "a@example.com"}).status_code, 429)
        for _ in range(5):
            self.client.post(reverse("signup"), {})
        self.assertEqual(self.client.post(reverse("signup"), {}).status_code, 429)

    def test_certificate_submissions_are_limited_per_student(self):
        self.client.force_login(self.student_user)
        data = {"skill": self.skill.pk, "title": "C", "url": "https://example.com/c"}
        for _ in range(10):
            self.client.post(reverse("certificate_submit"), data)
        self.assertEqual(self.client.post(reverse("certificate_submit"), data).status_code, 429)
        self.assertEqual(SkillCertificate.objects.filter(student=self.student).count(), 10)

    def test_get_requests_are_never_limited(self):
        for _ in range(15):
            self.assertEqual(self.client.get(reverse("login")).status_code, 200)

    def test_disabled_in_tests_by_default(self):
        with override_settings(RATELIMIT_ENABLED=False):
            for _ in range(12):
                self.assertNotEqual(self.client.post(reverse("login"), {}).status_code, 429)


class OwnershipTests(Base):
    """Students and companies can only reach their own objects (404, never someone else's data)."""

    def test_student_cannot_touch_another_students_skill_or_gig(self):
        theirs = StudentSkill.objects.create(student=self.other_student, skill=self.skill, source="explicit")
        gig = StudentFreelanceGig.objects.create(student=self.other_student, platform="khamsat", link="https://khamsat.com/x/2",
                                                 raw_text="x", project_title="P", status=StudentFreelanceGig.STATUS_NEEDS_PROOF)
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.post(reverse("skills_challenge_start", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("skills_api_recommendations", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("freelance_gig_proof", args=[gig.pk])).status_code, 404)

    def test_certificate_is_always_filed_under_the_signed_in_student(self):
        self.client.force_login(self.student_user)
        self.client.post(reverse("certificate_submit"), {"skill": self.skill.pk, "title": "C", "url": "https://example.com/c",
                                                         "student": self.other_student.pk})
        self.assertEqual(list(SkillCertificate.objects.values_list("student", flat=True)), [self.student.pk])


# ---------------------------------------------------------------- audit 2: hardening regressions
from django.core.exceptions import ValidationError  # noqa: E402
from django.test import Client  # noqa: E402

from internest_core.models import Application, Internship, PartnerProfile  # noqa: E402


@override_settings(MEDIA_ROOT=MEDIA)
class MediaHeaderTests(Base):
    def test_uploads_are_sandboxed_nosniff_and_private_ones_uncached(self):
        cert = submit_certificate(self.student, self.skill, "Cert", file=SimpleUploadedFile("c.pdf", b"%PDF-1.4 x", "application/pdf"))
        self.client.force_login(self.student_user)
        resp = self.client.get(reverse("serve_media", args=[cert.file.name]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("sandbox", resp["Content-Security-Policy"])
        self.assertIn("default-src 'none'", resp["Content-Security-Policy"])
        self.assertEqual(resp["X-Content-Type-Options"], "nosniff")
        self.assertEqual(resp["Cache-Control"], "private, no-store")

    def test_svg_logos_are_rejected(self):
        with self.assertRaises(ValidationError):
            PartnerProfile._meta.get_field("logo").run_validators(SimpleUploadedFile("x.svg", b"<svg onload=alert(1)>", "image/svg+xml"))


class SessionAndCsrfTests(Base):
    def test_logout_is_post_only_and_the_navbar_posts_it(self):
        self.client.force_login(self.student_user)
        page = self.client.get(reverse("course_list"))
        self.assertContains(page, f'<form id="logout-form" action="{reverse("logout")}" method="post"')
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)  # a link/image can't log people out
        self.assertIn("_auth_user_id", self.client.session)
        self.client.post(reverse("logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_state_changes_need_a_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.pro_user)
        self.assertEqual(client.post(reverse("startup_logo_update")).status_code, 403)
        self.assertEqual(client.post(reverse("logout")).status_code, 403)
        client.force_login(self.student_user)
        self.assertEqual(client.post(reverse("certificate_submit"), {"skill": self.skill.pk, "title": "x", "url": "https://e.x/c"}).status_code, 403)
        self.assertFalse(SkillCertificate.objects.exists())

    def test_session_cookie_is_http_only(self):
        from django.conf import settings
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertIn(settings.SESSION_COOKIE_SAMESITE, ("Lax", "Strict"))


class XssAndIdorTests(Base):
    def setUp(self):
        super().setUp()
        self.student.bio = '<script>alert("x")</script><img src=x onerror=alert(1)>'
        self.student.save(update_fields=["bio"])
        self.gig = Internship.objects.create(partner=self.pro, title="Gig", description="d", location="Cairo", required_majors="any",
                                             deadline=self.student.user.date_joined.date() + __import__("datetime").timedelta(days=400))
        self.app = Application.objects.create(internship=self.gig, applicant=self.student_user)

    def test_student_bio_is_escaped_for_companies(self):
        self.client.force_login(self.pro_user)
        page = self.client.get(reverse("partner_applicant", args=[self.app.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, '<script>alert("x")</script>')
        self.assertNotContains(page, "<img src=x onerror")
        self.assertContains(page, "&lt;script&gt;")

    def test_company_cannot_open_another_companys_applicant_or_cv(self):
        self.client.force_login(self.free_user)
        for name in ("partner_applicant", "partner_applicant_cv"):
            self.assertEqual(self.client.get(reverse(name, args=[self.app.pk])).status_code, 404)
        self.client.post(reverse("partner_applicant_decide", args=[self.app.pk]), {"decision": "shortlist"})
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, Application.STATUS_SUBMITTED)

    def test_student_cannot_open_company_pages_or_skill_reports_of_others(self):
        self.client.force_login(self.other_user)
        self.assertNotEqual(self.client.get(reverse("partner_applicant", args=[self.app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("skills_student_report", args=[self.student.pk])).status_code, 403)


class RetiredPaymentRecordTests(Base):
    """Company payments were removed: old orders stay as read-only records that nobody can activate, edit or delete."""

    def setUp(self):
        super().setUp()
        self.order = ProUpgradeRequest.objects.create(partner=self.free, list_price=800, final_price=800,
                                                      status=ProUpgradeRequest.STATUS_VERIFYING)
        self.boss = User.objects.create_superuser("boss", "boss@example.com", "pw")

    def test_admin_cannot_activate_change_or_delete_an_old_order(self):
        self.client.force_login(self.boss)
        changelist = reverse("admin:internest_startups_proupgraderequest_changelist")
        self.assertEqual(self.client.get(changelist).status_code, 200)  # still readable as a record
        self.client.post(changelist, {"action": "activate_requests", "_selected_action": [self.order.pk]})
        self.client.post(changelist, {"action": "delete_selected", "_selected_action": [self.order.pk], "post": "yes"})
        change = reverse("admin:internest_startups_proupgraderequest_change", args=[self.order.pk])
        self.client.post(change, {"status": ProUpgradeRequest.STATUS_ACTIVE})
        self.assertEqual(self.client.get(reverse("admin:internest_startups_proupgraderequest_add")).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:internest_startups_proupgraderequest_delete", args=[self.order.pk]),
                                          {"post": "yes"}).status_code, 403)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, ProUpgradeRequest.STATUS_VERIFYING)
        from internest_startups.models import HiringPass
        self.assertFalse(HiringPass.objects.exists())

    def test_no_company_can_reach_an_order_page(self):
        for user in (self.free_user, self.pro_user):
            self.client.force_login(user)
            for url in (f"/checkout/{self.order.pk}/success/", f"/startups/payments/{self.order.pk}/", "/checkout/"):
                self.assertEqual(self.client.get(url).status_code, 404)


@override_settings(RATELIMIT_ENABLED=True)
class AdminBruteForceTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_admin_login_shares_the_login_limit(self):
        url = reverse("admin:login")
        for _ in range(10):
            self.client.post(url, {"username": "boss", "password": "wrong"})
        self.assertEqual(self.client.post(url, {"username": "boss", "password": "wrong"}).status_code, 429)


# ---------------------------------------------------------------- courses: completion & certificates
import uuid  # noqa: E402

from internest_core.models import PartnerCourseSubmission, StudentEnrollment  # noqa: E402


class CourseAccessTests(Base):
    def setUp(self):
        super().setUp()
        self.course = PartnerCourseSubmission.objects.create(partner=self.pro, title="Finance 101", description="d", price=100,
                                                             instructor_name="X", status="Approved", skill=self.skill)
        self.enrollment = StudentEnrollment.objects.create(student=self.student, course=self.course, final_price=100)
        self.url = reverse("partner_course_complete", args=[self.enrollment.pk])

    def _status(self):
        self.enrollment.refresh_from_db()
        return self.enrollment.status

    def test_students_cannot_complete_their_own_course(self):
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertEqual(self._status(), StudentEnrollment.STATUS_ENROLLED)

    def test_other_companies_cannot_complete_it(self):
        self.client.force_login(self.free_user)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertEqual(self._status(), StudentEnrollment.STATUS_ENROLLED)

    def test_completion_needs_post_and_csrf(self):
        self.client.force_login(self.pro_user)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.pro_user)
        self.assertEqual(csrf_client.post(self.url).status_code, 403)
        self.assertEqual(self._status(), StudentEnrollment.STATUS_ENROLLED)
        self.client.post(self.url)
        self.assertEqual(self._status(), StudentEnrollment.STATUS_COMPLETED)

    def test_certificates_only_exist_for_completed_enrollments(self):
        self.assertEqual(self.client.get(reverse("course_certificate", args=[self.enrollment.certificate_id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("course_certificate", args=[uuid.uuid4()])).status_code, 404)

    def test_enrollment_needs_a_post(self):
        other = PartnerCourseSubmission.objects.create(partner=self.pro, title="Excel", description="d", price=50,
                                                       instructor_name="X", status="Approved")
        self.client.force_login(self.student_user)
        self.client.get(reverse("course_checkout", args=[other.pk]), {"confirm_purchase": "1"})
        self.assertFalse(StudentEnrollment.objects.filter(course=other).exists())

    def test_task_results_are_private(self):
        from internest_core.models import GamificationTask, StudentTaskRecord
        task = GamificationTask.objects.create(title="T", description="d")
        StudentTaskRecord.objects.create(student=self.student, task=task, correct=1, total=2)
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(reverse("task_result", args=[task.pk])).status_code, 404)


class ContentSecurityPolicyTests(Base):
    PAGES = ("landing", "login", "privacy", "university_landing", "signup")

    def test_every_page_carries_the_policy(self):
        for name in self.PAGES:
            with self.subTest(page=name):
                csp = self.client.get(reverse(name))["Content-Security-Policy"]
                for rule in ("default-src 'self'", "object-src 'none'", "base-uri 'self'", "frame-ancestors 'none'",
                             "img-src 'self' data: blob: https:"):
                    self.assertIn(rule, csp)
                self.assertRegex(csp, r"script-src 'self' 'nonce-[A-Za-z0-9_-]{22}' https://cdn\.jsdelivr\.net;")
                self.assertNotIn("unsafe-eval", csp)

    def test_signed_in_pages_redirects_and_404s_too(self):
        self.client.force_login(self.student_user)
        for resp in (self.client.get(reverse("course_list")), self.client.get(reverse("partner_dashboard")),
                     self.client.get("/definitely-not-a-page/")):
            self.assertIn("Content-Security-Policy", resp)

    def test_admin_allows_eval_for_its_ui_only(self):
        self.client.force_login(User.objects.create_superuser("boss", "boss@example.com", "pw"))
        self.assertIn("'unsafe-eval'", self.client.get(reverse("admin:index"))["Content-Security-Policy"])


# ---------------------------------------------------------------- skill challenges: server-side sessions
from internest_skills import challenge as challenge_engine  # noqa: E402
from internest_skills.models import ChallengeAttempt  # noqa: E402


class ChallengeIntegrityTests(Base):
    def setUp(self):
        super().setUp()
        self.ss = StudentSkill.objects.create(student=self.student, skill=self.skill, source="explicit")
        self.start_url = reverse("skills_challenge_start", args=[self.ss.pk])

    def test_start_needs_post_and_csrf(self):
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get(self.start_url).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.student_user)
        self.assertEqual(csrf_client.post(self.start_url).status_code, 403)
        self.assertFalse(ChallengeAttempt.objects.exists())

    def test_answers_need_post_csrf_and_the_owner(self):
        attempt = challenge_engine.start_attempt(self.ss)
        answer = reverse("skills_api_answer", args=[attempt.token])
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get(answer).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.student_user)
        body = {"item_id": attempt.item_ids[0], "choice_index": 0}
        self.assertEqual(csrf_client.post(answer, body, content_type="application/json").status_code, 403)
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.post(answer, body, content_type="application/json").status_code, 404)
        self.assertFalse(attempt.responses.exists())

    def test_cooldown_is_enforced_server_side(self):
        attempt = challenge_engine.start_attempt(self.ss)
        challenge_engine.terminate(attempt, "test")
        self.ss.refresh_from_db()
        with self.assertRaisesMessage(challenge_engine.ChallengeError, "48 hours"):
            challenge_engine.start_attempt(self.ss)

    def test_refresh_resumes_the_same_questions(self):
        attempt = challenge_engine.start_attempt(self.ss)
        again = challenge_engine.start_attempt(self.ss)  # page refresh / second tab: same stored session
        self.assertEqual((again.pk, again.item_ids), (attempt.pk, attempt.item_ids))
