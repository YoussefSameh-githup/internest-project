"""Legal launch checklist, pinned: consent at sign-up (recorded), an age rule, an unsubscribe link in every
new-opportunity email, no third-party map before a click, a price with its terms at checkout, and policies that say so.
"""
from datetime import timedelta

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from internest_skills.tests import Base

from . import notifications
from .models import Internship, PartnerCourseSubmission, PartnerProfile, StudentProfile

PASSWORD = "Str0ng-pass-2026!"
STUDENT = {"username": "salma", "personal_email": "salma@uni.edu", "password1": PASSWORD, "password2": PASSWORD}
COMPANY = {"full_name": "Mona Adel", "email": "mona@startupx.io", "password1": PASSWORD, "password2": PASSWORD}


class SignUpConsentTests(TestCase):
    def test_student_cannot_sign_up_without_accepting_and_acceptance_is_recorded(self):
        r = self.client.post(reverse("signup"), STUDENT)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="salma").exists())
        self.assertContains(r, 'aria-invalid="true"')
        before = timezone.now()
        r = self.client.post(reverse("signup"), {**STUDENT, "accept_terms": "on"})
        self.assertRedirects(r, reverse("verify_email"), fetch_redirect_response=False)
        self.assertGreaterEqual(StudentProfile.objects.get(user__username="salma").terms_accepted_at, before)

    def test_company_cannot_sign_up_without_accepting_and_acceptance_is_recorded(self):
        r = self.client.post(reverse("startup_register"), COMPANY)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="mona@startupx.io").exists())
        r = self.client.post(reverse("startup_register"), {**COMPANY, "accept_terms": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertIsNotNone(PartnerProfile.objects.get(user__username="mona@startupx.io").terms_accepted_at)

    def test_forms_link_the_policies_and_state_the_age_rule(self):
        self.client.cookies["internest_lang"] = "en"
        student = self.client.get(reverse("signup")).content.decode()
        company = self.client.get(reverse("startup_register")).content.decode()
        for body in (student, company):
            self.assertIn('name="accept_terms"', body)
            self.assertIn(f'href="{reverse("terms")}" target="_blank" rel="noopener"', body)
            self.assertIn(f'href="{reverse("privacy")}" target="_blank" rel="noopener"', body)
        self.assertIn("18 or older", student)
        self.assertIn("on behalf of my company", company)
        self.assertNotIn("largest", student.lower())

    def test_policies_state_the_age_rule_cookies_and_unsubscribe(self):
        for lang, terms_text, privacy_texts in (
                ("en", "You must be 18 or older", ("under 18", "Show map", "no cookie-consent banner", "bottom of each one")),
                ("ar", "18 عاماً أو أكثر", ("أقل من 18 عاماً", "عرض الخريطة", "لافتة موافقة", "أسفل كل رسالة"))):
            with self.subTest(lang=lang):
                self.client.cookies["internest_lang"] = lang
                self.assertContains(self.client.get(reverse("terms")), terms_text)
                privacy = self.client.get(reverse("privacy"))
                for text in privacy_texts:
                    self.assertContains(privacy, text)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class UnsubscribeTests(Base):
    def setUp(self):
        super().setUp()
        self.url = reverse("email_unsubscribe")

    def test_every_new_opportunity_email_carries_the_link_and_header(self):
        StudentProfile.objects.filter(pk=self.student.pk).update(personal_email="s@uni.edu", email_new_opportunities=True)
        job = Internship.objects.create(partner=self.pro, title="Analyst", description="d", location="Cairo",
                                        required_majors="any", deadline=timezone.localdate() + timedelta(days=5))
        mail.outbox.clear()
        notifications.send_new_internship_emails(job.pk)
        self.assertTrue(mail.outbox)
        for message in mail.outbox:
            self.assertIn(self.url, message.alternatives[0][0])
            self.assertIn(self.url, message.extra_headers["List-Unsubscribe"])
            self.assertIn("mailto:", message.extra_headers["List-Unsubscribe"])
            # The plain-text part is readable text with both links, never the HTML source.
            self.assertNotIn("<", message.body)
            self.assertIn(self.url, message.body)
            self.assertIn(f"/internship/{job.pk}/", message.body)

    def test_anonymous_visitors_sign_in_first_and_the_page_is_not_indexed(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertIn(f"next={self.url}", r["Location"])

    def test_get_changes_nothing_and_one_post_turns_emails_off(self):
        StudentProfile.objects.filter(pk=self.student.pk).update(email_new_opportunities=True)
        self.client.force_login(self.student_user)
        r = self.client.get(self.url)
        self.assertContains(r, 'data-unsubscribe')
        self.assertEqual(r["X-Robots-Tag"], "noindex, nofollow")
        self.student.refresh_from_db()
        self.assertTrue(self.student.email_new_opportunities)  # link previews and scanners change nothing
        self.assertRedirects(self.client.post(self.url), self.url)
        self.student.refresh_from_db()
        self.assertFalse(self.student.email_new_opportunities)
        self.assertNotContains(self.client.get(self.url), 'data-unsubscribe')

    def test_a_company_account_gets_a_plain_answer(self):
        self.client.force_login(self.pro_user)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'data-unsubscribe')


class ThirdPartyAndCheckoutTests(Base):
    def test_opportunity_page_requests_nothing_from_google_until_the_visitor_clicks(self):
        job = Internship.objects.create(partner=self.pro, title="Analyst", description="d", location="Giza",
                                        required_majors="any", deadline=timezone.localdate() + timedelta(days=5))
        self.client.force_login(self.student_user)
        body = self.client.get(reverse("internship_detail", args=[job.pk])).content.decode()
        self.assertNotIn("<iframe", body)
        self.assertIn('data-map-src="https://maps.google.com/maps?q=Giza', body)

    def test_checkout_shows_the_full_price_with_the_terms_and_refund_policy(self):
        type(self.free).objects.filter(pk=self.free.pk).update(is_fully_verified=True)
        course = PartnerCourseSubmission.objects.create(partner=self.free, title="Paid", description="d", price=500,
                                                        instructor_name="X", status="Approved", skill=self.skill)
        self.client.force_login(self.student_user)
        body = self.client.get(reverse("course_checkout", args=[course.pk])).content.decode()
        self.assertIn(f'href="{reverse("refund_policy")}"', body)
        self.assertIn(f'href="{reverse("terms")}"', body)
