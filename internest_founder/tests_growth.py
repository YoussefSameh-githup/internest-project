"""Tracked growth links: /follow/, /follow/<network>/, /join/ and the founder page."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import growth
from .models import LinkDaily, SignupAttribution

User = get_user_model()


def n(link, event, source=None):
    qs = LinkDaily.objects.filter(link=link, event=event)
    if source:
        qs = qs.filter(source=source)
    return sum(qs.values_list("count", flat=True))


class LinkTests(TestCase):
    def test_follow_counts_once_per_session_and_tags_source(self):
        r = self.client.get(reverse("follow") + "?from=ig")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, reverse("follow_go", args=["tiktok"]) + "?from=ig")
        self.client.get(reverse("follow") + "?from=ig")
        self.assertEqual(n("follow", "visit", "ig"), 1)

    def test_unknown_source_is_other(self):
        self.client.get(reverse("follow") + "?from=<script>")
        self.assertEqual(n("follow", "visit", "other"), 1)

    def test_go_redirects_and_counts(self):
        for net, url in growth.NETWORKS.items():
            r = self.client.get(reverse("follow_go", args=[net]) + "?from=fb")
            self.assertRedirects(r, url, fetch_redirect_response=False)
            self.assertEqual(n("follow", f"click_{net}", "fb"), 1)
        self.assertEqual(self.client.get(reverse("follow_go", args=["x"])).status_code, 404)

    def test_join_redirects_to_signup(self):
        r = self.client.get(reverse("join") + "?from=wa")
        self.assertRedirects(r, reverse("signup"), fetch_redirect_response=False)
        self.assertEqual(n("join", "visit", "wa"), 1)

    def test_new_account_is_credited_once(self):
        self.client.get(reverse("join") + "?from=tt")
        user = User.objects.create_user("new1", password="pw-Long-123")
        self.client.login(username="new1", password="pw-Long-123")
        self.client.logout()
        self.client.login(username="new1", password="pw-Long-123")
        row = SignupAttribution.objects.get(user=user)
        self.assertEqual((row.link, row.source), ("join", "tt"))
        self.assertEqual(n("join", "signup"), 1)

    def test_old_account_login_is_not_a_signup(self):
        user = User.objects.create_user("old1", password="pw-Long-123")
        User.objects.filter(pk=user.pk).update(date_joined=timezone.now() - timedelta(days=3))
        self.client.get(reverse("join"))
        self.client.login(username="old1", password="pw-Long-123")
        self.assertFalse(SignupAttribution.objects.exists())

    def test_no_link_no_credit(self):
        User.objects.create_user("plain", password="pw-Long-123")
        self.client.login(username="plain", password="pw-Long-123")
        self.assertFalse(SignupAttribution.objects.exists())

    def test_signup_form_flow_is_credited(self):
        """The real signup view logs the user in, which credits the link."""
        self.client.get(reverse("follow") + "?from=qr")
        user = User.objects.create_user("formuser", password="pw-Long-123")
        self.client.force_login(user)
        self.assertEqual(SignupAttribution.objects.get(user=user).link, "follow")


class FounderPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.founder = User.objects.create_superuser("founder", "f@x.com", "pw")
        cls.student = User.objects.create_user("student", password="pw")
        User.objects.filter(pk__in=[cls.founder.pk, cls.student.pk]).update(date_joined=timezone.now() - timedelta(days=9))

    def test_non_founder_forbidden(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("founder:growth")).status_code, 403)

    def test_page_shows_counts_and_links(self):
        growth.bump("join", "ig", "visit")
        growth.bump("join", "ig", "visit")
        growth.bump("join", "ig", "signup")
        growth.bump("follow", "ig", "click_instagram")
        self.client.force_login(self.founder)
        r = self.client.get(reverse("founder:growth"))
        self.assertEqual(r.status_code, 200)
        data = r.context["data"]
        self.assertEqual((data["join"]["visits"], data["join"]["signups"], data["join"]["rate"]), (2, 1, 50.0))
        self.assertEqual(data["follow"]["clicks_total"], 1)
        self.assertContains(r, "/follow/?from=ig")
        self.assertContains(r, "/join/?from=wa")
