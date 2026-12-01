"""In-app notices. The 2026-11-18 Talent Pool notice (anonymous summaries for unpaid companies) was retired with
company payments: students who still carry its key never see it, and it cannot be acted on."""
import importlib

from django.apps import apps
from django.urls import reverse

from internest_core import notices
from internest_core.models import StudentProfile
from internest_core.tests_applications import ApplicationsBase, _student

RETIRED = "talent_pool_summary"
URL = reverse("student_notice", args=[RETIRED])
TITLE = "We updated our privacy policy"
migration = importlib.import_module("internest_core.migrations.0024_student_pending_notices")


class RetiredNoticeTests(ApplicationsBase):
    def setUp(self):
        super().setUp()
        self.user, self.profile = _student("opted")
        StudentProfile.objects.filter(pk=self.profile.pk).update(talent_pool_visible=True)
        migration.queue_notice(apps, None)  # rows queued before the notice was retired keep the key
        self.profile.refresh_from_db()

    def test_stored_key_is_ignored_and_never_shown(self):
        self.assertEqual(self.profile.pending_notices, [RETIRED])
        self.assertEqual(notices.pending(self.profile), [])
        self.login_student(self.user)
        page = self.client.get(reverse("list"))
        self.assertNotContains(page, TITLE)
        self.assertNotContains(page, "Hiring Pass")

    def test_retired_key_cannot_be_acted_on(self):
        self.login_student(self.user)
        self.assertEqual(self.client.post(URL, {"action": "hide_from_pool"}).status_code, 404)
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.talent_pool_visible)  # nothing changed

    def test_add_refuses_unknown_keys(self):
        with self.assertRaises(AssertionError):
            notices.add(StudentProfile.objects.all(), RETIRED)
