"""Every API fails over by itself: the e-mail relay has a backup, and the admin hears only about full-chain failures."""
import smtplib
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.mail import EmailMessage
from django.core.mail.backends.base import BaseEmailBackend
from django.test import SimpleTestCase, TestCase, override_settings

from internest_app_project.settings import smtp_transport
from internest_core import api_registry
from internest_core.email_backend import MonitoredEmailBackend
from internest_core.models import APIIncident

ADMIN = "admin-alerts@example.com"
BACKUP = dict(EMAIL_BACKUP_HOST="smtp.backup.example", EMAIL_BACKUP_PORT=587, EMAIL_BACKUP_USE_TLS=True,
              EMAIL_BACKUP_USE_SSL=False, EMAIL_BACKUP_USER="u", EMAIL_BACKUP_PASSWORD="p")


class Relay(BaseEmailBackend):
    """A fake relay: records what it delivered; `fail_on` = 1-based message numbers it refuses (or "all")."""

    def __init__(self, fail_on=(), **kwargs):
        super().__init__(**kwargs)
        self.fail_on, self.delivered, self.calls = fail_on, [], 0

    def send_messages(self, messages):
        sent = 0
        for message in messages:
            self.calls += 1
            if self.fail_on == "all" or self.calls in self.fail_on:
                raise smtplib.SMTPServerDisconnected("relay down")
            self.delivered.append(message.subject)
            sent += 1
        return sent


def _messages(*subjects):
    return [EmailMessage(s, "body", "Internest <no.reply@example.com>", ["student@example.com"]) for s in subjects]


@override_settings(ADMIN_ALERT_EMAIL=ADMIN, DEFAULT_FROM_EMAIL="Internest <no.reply@example.com>",
                   MONITORED_EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", **BACKUP)
class EmailFailoverTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def _backend(self, primary, backup):
        with mock.patch("internest_core.email_backend.get_connection", return_value=primary):
            backend = MonitoredEmailBackend()
        patcher = mock.patch("internest_core.email_backend.backup_connection", return_value=backup)
        patcher.start()
        self.addCleanup(patcher.stop)
        return backend

    def test_primary_down_backup_delivers_and_nobody_is_emailed(self):
        primary, backup = Relay(fail_on="all"), Relay()
        with mock.patch("internest_core.api_monitor._send_admin") as alert:
            self.assertEqual(self._backend(primary, backup).send_messages(_messages("OTP")), 1)
        self.assertEqual(backup.delivered, ["OTP"])
        alert.assert_not_called()  # a backup answered: logged only
        incident = APIIncident.objects.get()
        self.assertEqual((incident.provider.key, incident.emailed), ("gmail_smtp", False))
        self.assertIn("Fallback worked", incident.failover_status)

    def test_both_relays_down_is_critical_and_the_original_error_is_raised(self):
        primary, backup = Relay(fail_on="all"), Relay(fail_on="all")
        with mock.patch("internest_core.api_monitor._send_admin", return_value=True) as alert:
            with self.assertRaises(smtplib.SMTPServerDisconnected):
                self._backend(primary, backup).send_messages(_messages("OTP"))
        self.assertEqual(alert.call_count, 2)  # main relay + backup relay: the service really stopped
        self.assertEqual(set(APIIncident.objects.values_list("provider__key", flat=True)), {"gmail_smtp", "backup_smtp"})
        self.assertTrue(all("No backup answered" in i.failover_status for i in APIIncident.objects.all()))

    def test_fail_silently_returns_zero_when_both_are_down(self):
        primary, backup = Relay(fail_on="all"), Relay(fail_on="all")
        with mock.patch("internest_core.api_monitor._send_admin", return_value=True):
            with mock.patch("internest_core.email_backend.get_connection", return_value=primary):
                backend = MonitoredEmailBackend(fail_silently=True)
            with mock.patch("internest_core.email_backend.backup_connection", return_value=backup):
                self.assertEqual(backend.send_messages(_messages("OTP")), 0)

    def test_a_batch_is_never_sent_twice(self):
        primary, backup = Relay(fail_on=(2,)), Relay()
        with mock.patch("internest_core.api_monitor._send_admin"):
            sent = self._backend(primary, backup).send_messages(_messages("one", "two", "three"))
        self.assertEqual(sent, 3)
        self.assertEqual(primary.delivered, ["one", "three"])
        self.assertEqual(backup.delivered, ["two"])  # only the refused message went through the backup

    def test_backup_is_not_opened_while_the_primary_works(self):
        primary = Relay()
        with mock.patch("internest_core.email_backend.backup_connection") as backup:
            with mock.patch("internest_core.email_backend.get_connection", return_value=primary):
                MonitoredEmailBackend().send_messages(_messages("OTP"))
        backup.assert_not_called()
        self.assertFalse(APIIncident.objects.exists())

    @override_settings(EMAIL_BACKUP_HOST="")
    def test_without_a_backup_a_failure_is_critical_right_away(self):
        primary = Relay(fail_on="all")
        with mock.patch("internest_core.email_backend.get_connection", return_value=primary), \
                mock.patch("internest_core.api_monitor._send_admin", return_value=True) as alert:
            with self.assertRaises(smtplib.SMTPServerDisconnected):
                MonitoredEmailBackend().send_messages(_messages("OTP"))
        alert.assert_called_once()

    def test_the_backup_is_a_registered_api(self):
        spec = api_registry.REGISTRY["backup_smtp"]
        self.assertEqual((spec.category, spec.env_var), ("email", "EMAIL_BACKUP_PASSWORD"))


class BackupTransportTests(SimpleTestCase):
    def test_unset_backup_has_no_host(self):
        self.assertEqual(smtp_transport({}, "EMAIL_BACKUP_", ""), ("", 587, True, False))

    def test_backup_ssl_and_the_primary_legacy_flag_does_not_leak(self):
        env = {"EMAIL_BACKUP_HOST": "smtp.backup.example", "EMAIL_BACKUP_USE_SSL": "true", "DJANGO_EMAIL_USE_TLS": "true"}
        self.assertEqual(smtp_transport(env, "EMAIL_BACKUP_", ""), ("smtp.backup.example", 465, False, True))

    def test_the_primary_is_unchanged(self):
        self.assertEqual(smtp_transport({}), ("smtp.gmail.com", 587, True, False))

    def test_real_backup_connection_uses_the_backup_settings_without_connecting(self):
        from django.core.mail.backends.smtp import EmailBackend as SMTPBackend

        from internest_core.email_backend import backup_connection

        with override_settings(**BACKUP), mock.patch("smtplib.SMTP") as smtp:
            conn = backup_connection()
            self.assertIsInstance(conn, SMTPBackend)
            self.assertEqual((conn.host, conn.port, conn.username, conn.use_tls), ("smtp.backup.example", 587, "u", True))
            smtp.assert_not_called()
        self.assertEqual(mail.outbox, [])
