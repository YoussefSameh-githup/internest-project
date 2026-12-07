"""Skill verification by certificate: submitted → under review → verified (skill badge) or rejected.

A link alone is never auto-verified (anyone can paste someone else's certificate URL); links on known
verification sites are only flagged so reviewers can check them first.
"""
import logging
from urllib.parse import urlparse

from django.db import transaction
from django.utils import timezone

from .models import SkillCertificate, StudentSkill

logger = logging.getLogger(__name__)

TRUSTED_ISSUER_HOSTS = ("coursera.org", "credly.com", "udemy.com", "edx.org", "linkedin.com", "credential.net",
                        "accredible.com", "freecodecamp.org", "datacamp.com", "google.com", "microsoft.com", "aws.amazon.com")


def is_trusted_link(url: str) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in TRUSTED_ISSUER_HOSTS)


REVIEW_ALERT_JOB = "certificate_review_alert"


@transaction.atomic
def submit_certificate(student, skill, title, issuer="", url="", file=None) -> SkillCertificate:
    """Store the certificate (under review), make sure the skill is on the student's list, and e-mail the team."""
    StudentSkill.objects.get_or_create(student=student, skill=skill,
                                       defaults={"source": StudentSkill.SOURCE_EXPLICIT, "evidence": f"Certificate: {title}"[:300]})
    cert = SkillCertificate.objects.create(student=student, skill=skill, title=title, issuer=issuer, url=url, file=file,
                                           trusted_issuer=is_trusted_link(url))
    schedule_review_alert(cert)
    return cert


def schedule_review_alert(cert) -> None:
    """After the commit (the worker must see the row), queue the "certificate to review" e-mail off the request."""
    cert_id, user_id = cert.pk, cert.student.user_id

    def enqueue():
        from django.contrib.auth import get_user_model

        from internest_core.async_tasks import enqueue as enqueue_task

        try:
            enqueue_task(REVIEW_ALERT_JOB, get_user_model()(pk=user_id), idempotency_key=f"cert:{cert_id}", cert_id=cert_id)
        except Exception:  # never fail the student's submission because the alert could not be queued
            logger.exception("Could not queue the review e-mail for certificate %s", cert_id)

    transaction.on_commit(enqueue)


def _absolute(path: str) -> str:
    from internest_core.seo import site_url
    from internest_core.signals import _absolute_url

    base = site_url()
    return f"{base}{path}" if base else _absolute_url(path)


def send_review_alert(cert_id) -> bool:
    """E-mail ADMIN_ALERT_EMAIL (from the platform's DEFAULT_FROM_EMAIL): who submitted what, and a direct link to the
    certificate in the admin, where Approve / Reject live. False when there is nothing to send."""
    from django.conf import settings
    from django.core.mail import send_mail
    from django.urls import reverse

    cert = (SkillCertificate.objects.select_related("student__user", "skill")
            .filter(pk=cert_id, status=SkillCertificate.STATUS_UNDER_REVIEW).first())
    to = getattr(settings, "ADMIN_ALERT_EMAIL", "")
    if cert is None or not to:
        return False
    user = cert.student.user
    name = user.get_full_name().strip() or user.username
    review_url = _absolute(reverse("admin:internest_skills_skillcertificate_change", args=[cert.pk]))
    queue_url = _absolute(reverse("admin:internest_skills_skillcertificate_changelist")
                          + f"?status__exact={SkillCertificate.STATUS_UNDER_REVIEW}")
    evidence = [f"Link / الرابط: {cert.url}" + ("  (known issuer / موقع معروف)" if cert.trusted_issuer else "")] if cert.url else []
    if cert.file:
        evidence.append("File / ملف: attached in the admin / مرفق في لوحة الإدارة")
    body = "\n".join([
        "شهادة جديدة تنتظر المراجعة / A new certificate is waiting for review",
        "",
        f"Student / الطالب: {name} <{user.email}>",
        f"Skill / المهارة: {cert.skill.name}",
        f"Certificate / الشهادة: {cert.title}" + (f" · {cert.issuer}" if cert.issuer else ""),
        *evidence,
        "",
        f"Review it (approve or reject) / راجعها ووثّقها: {review_url}",
        f"All certificates under review / كل الشهادات تحت المراجعة: {queue_url}",
    ])
    send_mail(f"شهادة للمراجعة: {name} · {cert.skill.name} / Certificate to review", body,
              settings.DEFAULT_FROM_EMAIL, [to], fail_silently=False)
    return True


@transaction.atomic
def verify_certificate(cert) -> bool:
    """Approve: the skill becomes Verified (an earlier challenge score is kept). True if the skill was upgraded."""
    now = timezone.now()
    cert.status, cert.reviewed_at = SkillCertificate.STATUS_VERIFIED, now
    cert.save(update_fields=["status", "reviewed_at"])
    ss, _created = StudentSkill.objects.get_or_create(student=cert.student, skill=cert.skill,
                                                      defaults={"source": StudentSkill.SOURCE_EXPLICIT})
    if ss.status == StudentSkill.STATUS_VERIFIED:
        return False
    ss.status, ss.verified_via, ss.verified_at = StudentSkill.STATUS_VERIFIED, StudentSkill.VIA_CERTIFICATE, now
    ss.save(update_fields=["status", "verified_via", "verified_at", "updated_at"])
    return True


def reject_certificate(cert):
    cert.status, cert.reviewed_at = SkillCertificate.STATUS_REJECTED, timezone.now()
    cert.save(update_fields=["status", "reviewed_at"])
