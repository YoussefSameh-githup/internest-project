"""Social inbox: one queue for Facebook / Instagram comments and messages (TikTok has no comment or DM API).

    ingest(platform, kind, external_id, text, ...)  store once (idempotent on platform + id), then classify on the queue
    classify(pk)      deterministic safety rules first, then the AI draft, then a check of the draft itself
    send(pk, text, user=None, auto=False)           the ONLY path that talks back to a platform

Safety model (owner-controlled in /founder/social/):
    * SocialSettings.paused (on by default) blocks every send, manual or automatic.
    * Mode A drafts only; mode B sends after a founder approves; mode C may auto-send, but only low-risk FAQ intents
      on platforms switched on one by one, and never anything a rule or the model flagged for a human.
    * Complaints, account security, payments, partnerships, personal-data requests, links and anything negative
      always stay with a human.
"""
import logging
import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import SocialInteraction as SI, SocialSettings

logger = logging.getLogger(__name__)

TASK = "social_reply"
CLASSIFY_JOB = "social_classify"
SEND_JOB = "social_send"
MAX_REPLY = 600

# Verified product facts (checked against the code on 2026-12-07). The model may only use these.
FACTS = """Internest (internest.app) connects students and fresh graduates in Egypt with startups for gigs and internships.
- Startups are joining soon. The team verifies every startup before it can post. No opportunities are published yet; never say there are, never give a date or a number.
- Free for students. The site works in Arabic and English. A university e-mail is optional.
- Now students can: build a profile; analyse a CV or LinkedIn PDF and get a score out of 100 with tips that open the exact field to fix; take timed skill tests (10 AI-generated questions, a second AI checks the answer key, one practical task at the end; after a failed attempt a retake opens after 48 hours with new questions); passing gives a "Verified skill" badge.
- Startups can sign up for free; the team verifies them first.
- Support: the person can write to us here; never ask for passwords, codes or card numbers."""

SYSTEM = """You answer comments and messages for Internest on Facebook and Instagram.
Use ONLY these facts:
{facts}
Rules: reply in the person's language (Egyptian Arabic if they wrote Arabic). Two short sentences at most, warm and human.
Never promise a job, an internship, a date, a number or a result. Never invent features, partners or opportunities.
Never ask for passwords, codes, card or ID numbers. Never argue. If you are not sure, set needs_human true.
needs_human must be true for: complaints, account access or security, payments or refunds, partnerships or sponsorship,
personal-data requests, legal topics, anything angry or negative, and anything the facts do not answer.
intent is one of: what_is, how_to_join, cost, opportunities, cv_help, skill_tests, company_signup, thanks, complaint,
account, payment, partnership, personal_data, spam, other.
Return JSON: language (ar/en/other), intent, sentiment (positive/neutral/negative), urgency (low/normal/high),
spam (bool), needs_human (bool), reason (short), reply (the draft, empty for spam)."""

SCHEMA = {"language": str, "intent": str, "sentiment": str, "urgency": str, "spam": bool, "needs_human": bool,
          "reason": str, "reply": str}

LOW_RISK_INTENTS = {"what_is", "how_to_join", "cost", "opportunities", "cv_help", "skill_tests", "company_signup", "thanks"}

_LINK = re.compile(r"(https?://|www\.|\bt\.me/|\bwa\.me/|\bbit\.ly/|\b[a-z0-9-]+\.(?:com|net|xyz|link|ru|top)\b)", re.I)
_HUMAN = re.compile(
    r"(password|passcode|otp|verification code|hack|scam|fraud|refund|chargeback|lawyer|legal|sue|partner(ship)?|sponsor|"
    r"delete my (data|account)|personal data|complain|"
    r"كلمة (السر|المرور)|باسورد|الباسورد|كود التحقق|الكود اللي|اتهكر|اتسرق|نصب|نصاب|حرامي|فلوسي|استرداد|ترجيع الفلوس|محامي|"
    r"قضية|شراكة|شراكه|رعاية|سبونسر|امسح بياناتي|احذف (حسابي|بياناتي)|بياناتي الشخصية|شكوى|شكوي)", re.I)
_PROMISE = re.compile(r"(guarantee|guaranteed|you will get (a|the) (job|internship)|نضمن|مضمون|هتتوظف|هتشتغل أكيد|أكيد هتتقبل)", re.I)
_SECRET_ASK = re.compile(r"(password|كلمة السر|كلمة المرور|الكود|code|card number|رقم الكارت|الرقم القومي)", re.I)
_OTHER_URL = re.compile(r"https?://(?!(www\.)?internest\.app)\S+|www\.(?!internest\.app)\S+", re.I)


def register_ai_task():
    from internest_ai.tasks import register_task

    register_task(TASK, schema=SCHEMA, private=True, description="Social inbox: classify + draft a reply (founder reviews)",
                  mock={"language": "ar", "intent": "how_to_join", "sentiment": "neutral", "urgency": "normal", "spam": False,
                        "needs_human": False, "reason": "mock", "reply": "سجّل ببلاش على internest.app وجهّز بروفايلك."})


# ---------------------------------------------------------------- ingest
def ingest(platform: str, kind: str, external_id: str, text: str, *, reply_target: str = "", author: str = "") -> SI | None:
    """Store one incoming event; a repeat delivery of the same id is ignored (webhooks retry). Returns the new row or None."""
    text = (text or "").strip()
    if not external_id or not text:
        return None
    try:
        with transaction.atomic():
            row = SI.objects.create(platform=platform, kind=kind, external_id=str(external_id)[:120], text=text[:4000],
                                    reply_target=str(reply_target or external_id)[:120], author=str(author or "")[:120])
    except IntegrityError:
        return None
    from internest_core.async_tasks import enqueue

    try:
        enqueue(CLASSIFY_JOB, None, idempotency_key=f"social-classify:{row.pk}", max_attempts=3, pk=row.pk)
    except Exception:  # queue full: the row stays "new" and the inbox shows it; nothing is lost
        logger.warning("social: classify job not queued for %s", row.pk, exc_info=True)
    return row


# ---------------------------------------------------------------- rules
def rule_flags(text: str) -> tuple[bool, bool, str]:
    """(spam, needs_human, reason) from deterministic rules on the incoming text."""
    if _LINK.search(text or ""):
        return True, True, "contains a link"
    if _HUMAN.search(text or ""):
        return False, True, "sensitive topic"
    return False, False, ""


def check_reply(reply: str) -> str:
    """'' when the draft is safe to send, otherwise why a human must look at it."""
    reply = (reply or "").strip()
    if not reply:
        return "empty draft"
    if len(reply) > MAX_REPLY:
        return "draft too long"
    if _PROMISE.search(reply):
        return "draft promises an outcome"
    if _SECRET_ASK.search(reply):
        return "draft mentions secrets"
    if _OTHER_URL.search(reply):
        return "draft links outside internest.app"
    return ""


# ---------------------------------------------------------------- classify + draft
def classify(pk: int) -> SI:
    row = SI.objects.get(pk=pk)
    if row.status != SI.NEW:
        return row
    spam, human, reason = rule_flags(row.text)
    ai = {}
    if not spam:
        try:
            from internest_ai import engine

            ai = engine.run(TASK, system=SYSTEM.format(facts=FACTS), data={"platform": row.platform, "kind": row.kind,
                            "text": row.text}, max_tokens=400, cache=False)
        except Exception as exc:  # AI down: keep the row for a human, never guess
            logger.warning("social: AI draft failed for %s: %s", pk, exc)
            human, reason = True, reason or "AI unavailable"
    draft = (ai.get("reply") or "").strip()
    bad = check_reply(draft) if draft else ""
    intent = (ai.get("intent") or ("spam" if spam else ""))[:40]
    needs_human = bool(human or ai.get("needs_human", True) or bad or intent not in LOW_RISK_INTENTS
                       or ai.get("sentiment") == "negative")
    row.language = (ai.get("language") or "")[:8]
    row.intent = intent
    row.sentiment = (ai.get("sentiment") or "")[:12]
    row.urgency = (ai.get("urgency") or "")[:12]
    row.spam = bool(spam or ai.get("spam"))
    row.needs_human = needs_human
    row.reason = (reason or bad or ai.get("reason") or "")[:200]
    row.draft = "" if row.spam else draft[:MAX_REPLY + 200]
    row.status = SI.DRAFTED
    row.save()
    if not row.needs_human and not row.spam and row.draft and SocialSettings.load().auto_allowed(row.platform):
        try:
            send(row.pk, row.draft, auto=True)
        except Exception:  # stays in the inbox as drafted or failed; a human sees it
            logger.warning("social: auto-send failed for %s", row.pk, exc_info=True)
        row.refresh_from_db()
    return row


# ---------------------------------------------------------------- send
class SendBlocked(Exception):
    pass


def send(pk: int, text: str, *, user=None, auto: bool = False) -> SI:
    """Post the reply on the platform. Refused while paused, in draft-only mode, for TikTok, or for an unsafe text."""
    from . import social_meta

    settings_row = SocialSettings.load()
    row = SI.objects.get(pk=pk)
    text = (text or "").strip()
    if settings_row.paused:
        raise SendBlocked("paused")
    if settings_row.mode == SocialSettings.DRAFT:
        raise SendBlocked("draft-only mode")
    if auto and not settings_row.auto_allowed(row.platform):
        raise SendBlocked("auto off")
    if row.platform == SI.TIKTOK:
        raise SendBlocked("TikTok has no reply API: answer in the app")
    if row.status == SI.SENT:
        raise SendBlocked("already sent")
    problem = check_reply(text)
    if problem:
        raise SendBlocked(problem)
    try:
        social_meta.reply(row.platform, row.kind, row.reply_target, text)
    except Exception as exc:
        SI.objects.filter(pk=pk).update(status=SI.FAILED, error=str(exc)[:300])
        raise
    SI.objects.filter(pk=pk).update(status=SI.SENT, sent_text=text, error="", auto_sent=auto, handled_at=timezone.now(),
                                    handled_by=user if user is not None and getattr(user, "pk", None) else None)
    return SI.objects.get(pk=pk)
