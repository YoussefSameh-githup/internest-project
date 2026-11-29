"""SMTP relay settings come from the environment (Brevo in production) and default to the original Gmail transport."""
from unittest import mock

from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.mail.backends.smtp import EmailBackend as SMTPBackend
from django.test import SimpleTestCase, override_settings

from internest_app_project.settings import smtp_transport
from internest_core.api_registry import REGISTRY
from internest_core.email_backend import MonitoredEmailBackend, provider_key


class SMTPTransportTests(SimpleTestCase):
    def test_unset_environment_keeps_the_original_gmail_transport(self):
        self.assertEqual(smtp_transport({}), ("smtp.gmail.com", 587, True, False))

    def test_brevo_starttls(self):
        env = {"EMAIL_HOST": "smtp-relay.brevo.com", "EMAIL_PORT": "587", "EMAIL_USE_TLS": "true", "EMAIL_USE_SSL": "false"}
        self.assertEqual(smtp_transport(env), ("smtp-relay.brevo.com", 587, True, False))

    def test_implicit_ssl_switches_tls_off_and_defaults_to_465(self):
        self.assertEqual(smtp_transport({"EMAIL_HOST": "smtp-relay.brevo.com", "EMAIL_USE_SSL": "1"}), ("smtp-relay.brevo.com", 465, False, True))

    def test_tls_and_ssl_together_are_refused(self):
        with self.assertRaises(ImproperlyConfigured):
            smtp_transport({"EMAIL_USE_TLS": "true", "EMAIL_USE_SSL": "true"})

    def test_the_legacy_django_email_use_tls_flag_is_still_honoured(self):
        self.assertFalse(smtp_transport({"DJANGO_EMAIL_USE_TLS": "false"})[2])
        self.assertTrue(smtp_transport({"DJANGO_EMAIL_USE_TLS": "false", "EMAIL_USE_TLS": "true"})[2])

    def test_blank_values_fall_back_to_defaults(self):
        self.assertEqual(smtp_transport({"EMAIL_HOST": "", "EMAIL_PORT": "", "EMAIL_USE_TLS": " "}), ("smtp.gmail.com", 587, True, False))


@override_settings(MONITORED_EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", EMAIL_HOST="smtp-relay.brevo.com",
                   EMAIL_PORT=587, EMAIL_USE_TLS=True, EMAIL_USE_SSL=False, EMAIL_HOST_USER="login", EMAIL_HOST_PASSWORD="key")
class MonitoredBackendUsesTheRelayTests(SimpleTestCase):
    def test_the_wrapped_smtp_backend_is_built_from_the_relay_settings_without_connecting(self):
        with mock.patch("smtplib.SMTP") as smtp:
            backend = MonitoredEmailBackend()
            inner = backend.inner
            self.assertIsInstance(inner, SMTPBackend)
            self.assertEqual((inner.host, inner.port, inner.use_tls, inner.use_ssl), ("smtp-relay.brevo.com", 587, True, False))
            self.assertEqual((inner.username, inner.password), ("login", "key"))
            smtp.assert_not_called()  # building the backend never opens a connection or sends mail
        self.assertEqual(mail.outbox, [])

    def test_relay_failures_keep_the_existing_provider_key_and_describe_the_relay(self):
        self.assertEqual(provider_key("django.core.mail.backends.smtp.EmailBackend"), "gmail_smtp")
        spec = REGISTRY["gmail_smtp"]
        self.assertIn("EMAIL_HOST", spec.name)
        self.assertLessEqual(len(spec.name), 120)  # APIProvider.name max_length
        self.assertEqual(spec.env_var, "EMAIL_HOST_PASSWORD")
