"""CV tips link to the exact place that fixes them, quiz generation stays fast, certificates e-mail the review team."""
import smtplib
from unittest import mock

from django.core import mail
from django.template.loader import render_to_string
from django.test import override_settings
from django.urls import reverse

from internest_core.async_tasks import RetryTask

from . import cv_facts, quizgen
from .certificates import send_review_alert, submit_certificate, verify_certificate
from .jobs import certificate_review_alert_job
from .models import SkillCertificate
from .tests import Base


class CvTipFixLinkTests(Base):
    def test_every_tip_has_a_fix_target(self):
        self.assertEqual(set(cv_facts.FIX_TARGETS), set(cv_facts.MISSING))

    def test_tips_point_to_the_builder_step_and_field(self):
        builder = reverse("cv_builder")
        self.assertEqual(cv_facts.fix_url("email"), builder + "?step=0&focus=cv-email")
        self.assertEqual(cv_facts.fix_url("education_dates"), builder + "?step=1")
        self.assertEqual(cv_facts.fix_url("quantified"), builder + "?step=2")
        self.assertEqual(cv_facts.fix_url("projects"), builder + "?step=3")
        self.assertEqual(cv_facts.fix_url("few_skills"), builder + "?step=4&focus=cv-skill")
        self.assertEqual(cv_facts.fix_url("certifications"), reverse("student_dashboard") + "#mf-certs-title")

    def test_describe_carries_the_link(self):
        rows = cv_facts.describe({"missing": ["phone", "projects", "unknown-code"]})
        self.assertEqual([(r["code"], r["fix_url"]) for r in rows],
                         [("phone", cv_facts.fix_url("phone")), ("projects", cv_facts.fix_url("projects"))])

    def test_the_plus_is_a_link_with_an_accessible_name(self):
        html = render_to_string("skills/_cv_analysis.html", {"analysis": {
            "score": 40, "level": "low", "facts": {}, "missing": cv_facts.describe({"missing": ["email"]})}})
        self.assertIn(f'class="cva__fix" href="{cv_facts.fix_url("email")}"', html.replace("&amp;", "&"))
        self.assertIn('aria-label="Fix it: An email address"', html)

    def test_builder_opens_the_requested_step(self):
        self.client.force_login(self.student_user)
        page = self.client.get(reverse("cv_builder") + "?step=2")
        self.assertContains(page, 'new URLSearchParams(window.location.search)')
        self.assertContains(page, 'params.get("focus")')

    def test_certificates_card_is_the_landing_spot(self):
        self.client.force_login(self.student_user)
        self.assertContains(self.client.get(reverse("student_dashboard")), 'id="mf-certs-title"')


class QuizSpeedTests(Base):
    def test_generation_fails_over_after_30_seconds(self):
        from internest_ai import engine

        with mock.patch.object(engine, "run", return_value={"q": []}) as run:
            quizgen.request_raw_items(self.skill)
        self.assertEqual(run.call_args.kwargs["timeout"], quizgen.GENERATION_TIMEOUT)
        self.assertLessEqual(quizgen.GENERATION_TIMEOUT, 30)

    def test_every_start_button_explains_a_slow_preparation(self):
        from pathlib import Path

        from django.conf import settings

        base = Path(settings.BASE_DIR)
        for rel in ("internest_core/templates/internship/detail.html", "internest_core/templates/internship/task_list.html",
                    "internest_skills/templates/skills/hub.html", "internest_skills/templates/skills/market_fit.html"):
            source = (base / rel).read_text(encoding="utf-8")
            with self.subTest(template=rel):
                self.assertEqual(source.count("Preparing your questions…"), source.count("data-async-timeout="))


@override_settings(ADMIN_ALERT_EMAIL="review-team@example.com", DEFAULT_FROM_EMAIL="Internest <no-reply@example.com>",
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SITE_URL="https://internest.test")
class CertificateReviewEmailTests(Base):
    def setUp(self):
        super().setUp()
        self.student_user.first_name, self.student_user.last_name = "Mona", "Adel"
        self.student_user.save(update_fields=["first_name", "last_name"])

    def test_submitting_emails_the_team_with_the_student_name_and_admin_link(self):
        self.client.force_login(self.student_user)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("certificate_submit"), {"skill": self.skill.pk, "title": "Valuation",
                                                             "url": "https://coursera.org/verify/XYZ"})
        cert = SkillCertificate.objects.get(student=self.student)
        [message] = mail.outbox
        self.assertEqual(message.to, ["review-team@example.com"])
        self.assertEqual(message.from_email, "Internest <no-reply@example.com>")
        self.assertIn("Mona Adel", message.subject)
        self.assertIn(self.skill.name, message.subject)
        admin_url = "https://internest.test" + reverse("admin:internest_skills_skillcertificate_change", args=[cert.pk])
        self.assertIn(admin_url, message.body)
        self.assertIn("https://coursera.org/verify/XYZ  (known issuer", message.body)

    def test_nothing_is_sent_for_a_certificate_already_reviewed(self):
        cert = submit_certificate(self.student, self.skill, "Valuation", url="https://example.com/c")
        verify_certificate(cert)
        self.assertFalse(send_review_alert(cert.pk))
        self.assertEqual(mail.outbox, [])

    @override_settings(ADMIN_ALERT_EMAIL="")
    def test_no_recipient_configured_sends_nothing(self):
        cert = submit_certificate(self.student, self.skill, "Valuation", url="https://example.com/c")
        self.assertFalse(send_review_alert(cert.pk))
        self.assertEqual(mail.outbox, [])

    def test_smtp_failure_retries_the_job_and_never_blocks_the_student(self):
        cert = submit_certificate(self.student, self.skill, "Valuation", url="https://example.com/c")
        with mock.patch("django.core.mail.send_mail", side_effect=smtplib.SMTPServerDisconnected("down")), \
                self.assertRaises(RetryTask):
            certificate_review_alert_job(self.student_user.pk, cert.pk)
        self.client.force_login(self.student_user)
        with mock.patch("internest_core.async_tasks.enqueue", side_effect=RuntimeError("queue down")), \
                self.assertLogs("internest_skills.certificates", "ERROR"), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("certificate_submit"), {"skill": self.skill.pk, "title": "Second",
                                                                        "url": "https://example.com/d"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SkillCertificate.objects.filter(student=self.student).count(), 2)
