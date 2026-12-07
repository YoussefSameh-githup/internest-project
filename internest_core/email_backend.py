"""Email backend that watches the real one (SendGrid via django-anymail, or the SMTP relay) and reports its failures.

settings.EMAIL_BACKEND points here; settings.MONITORED_EMAIL_BACKEND is the backend that actually delivers. Every email the
site sends (verification codes, notifications, admin alerts) therefore gets the same alerting as the AI APIs.

Automatic failover: when EMAIL_BACKUP_HOST is set (a second SMTP relay, e.g. another free provider with internest.app
verified), a message the primary cannot deliver is sent through the backup instead. Like the AI chain, a failure the backup
absorbed is only logged; the admin is e-mailed only when BOTH relays failed (api_monitor.failover_scope). Messages go one by
one, so a failure half-way through a batch never re-sends the messages the primary already delivered.
"""
import logging

from django.conf import settings
from django.core.mail import get_connection
from django.core.mail.backends.base import BaseEmailBackend

from .api_monitor import failover_scope, report_failure, sending_alert

logger = logging.getLogger(__name__)

BACKUP_KEY = "backup_smtp"
SMTP_BACKEND = "django.core.mail.backends.smtp.EmailBackend"


def provider_key(real_backend: str) -> str:
    return "sendgrid" if "anymail" in real_backend else "gmail_smtp"


def backup_configured() -> bool:
    return bool((getattr(settings, "EMAIL_BACKUP_HOST", "") or "").strip())


def backup_connection(**kwargs):
    """The backup SMTP relay (always raises on failure; the wrapper decides what to do)."""
    return get_connection(
        SMTP_BACKEND, fail_silently=False, host=settings.EMAIL_BACKUP_HOST.strip(), port=settings.EMAIL_BACKUP_PORT,
        username=settings.EMAIL_BACKUP_USER, password=settings.EMAIL_BACKUP_PASSWORD,
        use_tls=settings.EMAIL_BACKUP_USE_TLS, use_ssl=settings.EMAIL_BACKUP_USE_SSL,
        timeout=getattr(settings, "EMAIL_TIMEOUT", None) or 20, **kwargs)


class MonitoredEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.real_backend = settings.MONITORED_EMAIL_BACKEND
        # The inner backend always raises; this wrapper reports the failure and then honours fail_silently itself.
        self.inner = get_connection(self.real_backend, fail_silently=False, **kwargs)
        self._backup = None  # opened only when the primary actually fails

    def open(self):
        return self.inner.open()

    def close(self):
        try:
            return self.inner.close()
        finally:
            if self._backup is not None:
                try:
                    self._backup.close()
                except Exception:
                    logger.warning("Closing the backup SMTP connection failed", exc_info=True)

    def _report(self, key, exc):
        if not sending_alert():  # a failing alert email must not raise another alert
            report_failure(key, "Transactional email", exc)

    def send_messages(self, email_messages):
        if not backup_configured():
            try:
                return self.inner.send_messages(email_messages)
            except Exception as exc:
                self._report(provider_key(self.real_backend), exc)
                if not self.fail_silently:
                    raise
                return 0
        sent = 0
        for message in email_messages:
            sent += self._send_with_failover(message)
        return sent

    def _send_with_failover(self, message) -> int:
        first_error = None
        with failover_scope() as scope:
            try:
                return self.inner.send_messages([message])
            except Exception as exc:
                first_error = exc
                self._report(provider_key(self.real_backend), exc)
            try:
                if self._backup is None:
                    self._backup = backup_connection()
                sent = self._backup.send_messages([message])
                scope.served_by = "Backup SMTP relay"
                logger.warning("Email delivered through the backup SMTP relay after the primary failed (%s)", type(first_error).__name__)
                return sent
            except Exception as exc:
                self._report(BACKUP_KEY, exc)
        if not self.fail_silently:
            raise first_error
        return 0
