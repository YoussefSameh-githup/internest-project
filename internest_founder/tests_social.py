"""Social inbox: Meta webhook auth, idempotent ingest, safety rules, owner controls, and that nothing is ever posted
unless the founder allowed it."""
import hashlib
import hmac
import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from . import social, social_meta
from .models import SocialInteraction as SI, SocialSettings

User = get_user_model()
SECRET, VERIFY = "s" * 40, "verify-me"
META = {"META_APP_SECRET": SECRET, "META_VERIFY_TOKEN": VERIFY, "META_PAGE_TOKEN": "pt", "META_IG_TOKEN": "it",
        "META_PAGE_ID": "999"}


def _sig(body: bytes) -> str:
    return "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


FB_COMMENT = {"object": "page", "entry": [{"changes": [{"field": "feed", "value": {
    "item": "comment", "verb": "add", "comment_id": "c1", "message": "ازاي اسجل؟", "from": {"id": "5", "name": "Mona"}}}]}]}


class Base(TestCase):
    def setUp(self):
        patcher = mock.patch("internest_core.async_tasks.enqueue")
        self.enqueue = patcher.start()
        self.addCleanup(patcher.stop)
        social.register_ai_task()
        from internest_ai import tasks

        ai = mock.patch("internest_ai.engine.run", return_value=dict(tasks.get_task(social.TASK).mock))
        ai.start()  # tests never call a real model
        self.addCleanup(ai.stop)

    def allow(self, mode=SocialSettings.APPROVAL, **kw):
        prefs = SocialSettings.load()
        prefs.paused, prefs.mode = False, mode
        for k, v in kw.items():
            setattr(prefs, k, v)
        prefs.save()


@override_settings(**META)
class WebhookTests(Base):
    url = "/founder/social/webhooks/meta/"

    def test_off_without_secrets(self):
        with override_settings(META_APP_SECRET=""):
            self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_handshake(self):
        ok = self.client.get(self.url, {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "42"})
        self.assertEqual(ok.content, b"42")
        bad = self.client.get(self.url, {"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"})
        self.assertEqual(bad.status_code, 403)

    def test_bad_signature_rejected(self):
        body = json.dumps(FB_COMMENT).encode()
        r = self.client.post(self.url, body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256="sha256=00")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(SI.objects.exists())

    def test_signed_comment_stored_once(self):
        body = json.dumps(FB_COMMENT).encode()
        for _ in range(2):  # Meta retries the same delivery
            r = self.client.post(self.url, body, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=_sig(body))
            self.assertEqual(r.status_code, 200)
        row = SI.objects.get()
        self.assertEqual((row.platform, row.kind, row.reply_target, row.author), (SI.FACEBOOK, SI.COMMENT, "c1", "Mona"))
        self.assertEqual(self.enqueue.call_count, 1)

    def test_own_replies_and_echoes_skipped(self):
        own = {"object": "page", "entry": [{"changes": [{"field": "feed", "value": {
            "item": "comment", "verb": "add", "comment_id": "c2", "message": "hi", "from": {"id": "999"}}}],
            "messaging": [{"sender": {"id": "7"}, "message": {"mid": "m1", "text": "x", "is_echo": True}}]}]}
        self.assertEqual(social_meta.parse(own), [])

    def test_instagram_message_parsed(self):
        ev = social_meta.parse({"object": "instagram", "entry": [{"messaging": [
            {"sender": {"id": "77"}, "message": {"mid": "m9", "text": "how much?"}}]}]})
        self.assertEqual(ev[0]["platform"], SI.INSTAGRAM)
        self.assertEqual((ev[0]["kind"], ev[0]["reply_target"]), (SI.MESSAGE, "77"))


class RuleTests(Base):
    def test_links_and_sensitive_topics_need_a_human(self):
        self.assertEqual(social.rule_flags("check bit.ly/xyz")[:2], (True, True))
        self.assertEqual(social.rule_flags("حسابي اتهكر")[:2], (False, True))
        self.assertEqual(social.rule_flags("عايز اعرف ازاي اسجل")[:2], (False, False))

    def test_unsafe_drafts_blocked(self):
        self.assertTrue(social.check_reply("نضمن لك وظيفة"))
        self.assertTrue(social.check_reply("ابعتلي كلمة السر"))
        self.assertTrue(social.check_reply("see https://other.com"))
        self.assertEqual(social.check_reply("سجّل على https://internest.app"), "")

    def test_classify_sensitive_stays_with_human(self):
        row = social.ingest(SI.FACEBOOK, SI.COMMENT, "x1", "عايز ترجيع الفلوس")
        row = social.classify(row.pk)
        self.assertTrue(row.needs_human)
        self.assertEqual(row.status, SI.DRAFTED)


@override_settings(**META)
class SendTests(Base):
    def setUp(self):
        super().setUp()
        self.row = social.ingest(SI.INSTAGRAM, SI.COMMENT, "ig1", "ازاي اسجل؟")

    def test_default_is_paused_and_draft_only(self):
        prefs = SocialSettings.load()
        self.assertTrue(prefs.paused)
        self.assertEqual(prefs.mode, SocialSettings.DRAFT)
        with mock.patch.object(social_meta, "reply") as reply, self.assertRaises(social.SendBlocked):
            social.send(self.row.pk, "سجّل ببلاش على internest.app")
        reply.assert_not_called()

    def test_draft_mode_blocks(self):
        self.allow(mode=SocialSettings.DRAFT)
        with self.assertRaises(social.SendBlocked):
            social.send(self.row.pk, "ok")

    def test_tiktok_blocked(self):
        self.allow()
        row = social.ingest(SI.TIKTOK, SI.COMMENT, "tt1", "hi")
        with self.assertRaises(social.SendBlocked):
            social.send(row.pk, "hello")

    def test_approved_send_posts_once(self):
        self.allow()
        with mock.patch.object(social_meta, "reply") as reply:
            social.send(self.row.pk, "سجّل ببلاش على internest.app")
            with self.assertRaises(social.SendBlocked):
                social.send(self.row.pk, "again")
        reply.assert_called_once_with(SI.INSTAGRAM, SI.COMMENT, "ig1", "سجّل ببلاش على internest.app")
        self.row.refresh_from_db()
        self.assertEqual((self.row.status, self.row.auto_sent), (SI.SENT, False))

    def test_platform_error_marks_failed(self):
        self.allow()
        with mock.patch.object(social_meta, "reply", side_effect=RuntimeError("Meta API 400")):
            with self.assertRaises(RuntimeError):
                social.send(self.row.pk, "سجّل على internest.app")
        self.row.refresh_from_db()
        self.assertEqual(self.row.status, SI.FAILED)

    def test_auto_only_when_switched_on(self):
        with mock.patch.object(social_meta, "reply") as reply:
            social.classify(self.row.pk)  # mock AI: low-risk how_to_join, but auto is off
            reply.assert_not_called()
            self.allow(mode=SocialSettings.AUTO, auto_instagram=True)
            row = social.ingest(SI.INSTAGRAM, SI.COMMENT, "ig2", "ازاي اسجل؟")
            row = social.classify(row.pk)
        self.assertEqual((row.status, row.auto_sent), (SI.SENT, True))
        reply.assert_called_once()

    def test_auto_never_for_flagged(self):
        self.allow(mode=SocialSettings.AUTO, auto_instagram=True)
        row = social.ingest(SI.INSTAGRAM, SI.COMMENT, "ig3", "حسابي اتهكر")
        with mock.patch.object(social_meta, "reply") as reply:
            row = social.classify(row.pk)
        reply.assert_not_called()
        self.assertEqual(row.status, SI.DRAFTED)

    def test_reply_uses_graph_endpoints(self):
        resp = mock.Mock(status_code=200)
        with mock.patch("internest_founder.social_meta.monitored_api_call", return_value=resp) as call:
            social_meta.reply(SI.FACEBOOK, SI.COMMENT, "c1", "hi")
            social_meta.reply(SI.INSTAGRAM, SI.COMMENT, "ig1", "hi")
        urls = [c.args[3] for c in call.call_args_list]
        self.assertTrue(urls[0].startswith("https://graph.facebook.com/") and urls[0].endswith("/c1/comments"))
        self.assertTrue(urls[1].startswith("https://graph.instagram.com/") and urls[1].endswith("/ig1/replies"))
        self.assertEqual(call.call_args_list[0].args[0], "meta_graph")


class InboxViewTests(Base):
    @classmethod
    def setUpTestData(cls):
        cls.founder = User.objects.create_superuser("founder", "f@x.com", "pw")
        cls.student = User.objects.create_user("student", password="pw")

    def test_non_founder_forbidden(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("founder:social")).status_code, 403)

    def test_inbox_and_controls(self):
        self.client.force_login(self.founder)
        row = social.ingest(SI.FACEBOOK, SI.COMMENT, "v1", "ازاي اسجل؟")
        r = self.client.get(reverse("founder:social"))
        self.assertContains(r, "ازاي اسجل؟")
        self.client.post(reverse("founder:social"), {"op": "settings", "mode": "approval"})
        prefs = SocialSettings.load()
        self.assertEqual((prefs.paused, prefs.mode), (False, SocialSettings.APPROVAL))
        self.client.post(reverse("founder:social"), {"op": "stop"})
        self.assertTrue(SocialSettings.load().paused)
        with mock.patch.object(social_meta, "reply") as reply:
            self.client.post(reverse("founder:social"), {"op": "send", "id": row.pk, "text": "سجّل على internest.app"})
        reply.assert_not_called()  # paused by the emergency stop
        self.client.post(reverse("founder:social"), {"op": "manual", "id": row.pk, "text": "answered in app"})
        row.refresh_from_db()
        self.assertEqual((row.status, row.sent_text), (SI.SENT, "answered in app"))
