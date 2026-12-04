"""The employer journey: where a company stands on its way to hiring, computed from real records. Everything is free.

    account → complete profile → verified by our team → post an opportunity → published after review

Shown as a status strip on the dashboard (no buttons: the dashboard cards below are the single place for each action).
"""
from django.utils.translation import gettext_lazy as _

STEPS = [
    ("account", _("Account created")),
    ("profile", _("Company profile complete")),
    ("verified", _("Verified by our team")),
    ("posted", _("Opportunity posted")),
    ("published", _("Opportunity published after review")),
]

NEXT_HINTS = {
    "closed_wait": _("Your opportunity is closed and this month's post is used. You can post a new one on %(date)s."),
    "closed_post": _("Your opportunity is closed. Post a new one to continue."),
    "profile": _("Next: complete your company profile to 100%."),
    "verified": _("Next: our team verifies your company, usually within 24 hours. Meanwhile you can see live talent numbers."),
    "posted": _("Next: post your first opportunity."),
    "published": _("Next: our team reviews your opportunity before students see it. Meanwhile, search the Talent Pool."),
}


def next_post_date():
    """First day of next month: when the monthly post comes back."""
    from django.utils import timezone

    today = timezone.localdate()
    return today.replace(year=today.year + (today.month == 12), month=today.month % 12 + 1, day=1)


def employer_journey(partner, active_opportunities: int, quota_reached: bool = False):
    """[{key, label, done, current}] plus the next hint, or None for universities and once every step is done."""
    if partner is None or partner.is_academic:
        return None
    from internest_core.models import Internship, PartnerInternshipSubmission

    pending = active_opportunities == 0 and PartnerInternshipSubmission.objects.filter(partner=partner, status="Pending").exists()
    had_one = active_opportunities > 0 or pending or Internship.objects.filter(partner=partner).exists()
    posted = had_one
    done = {
        "account": True,
        "profile": partner.profile_completion_score >= 100,
        "verified": bool(partner.is_fully_verified),
        "posted": posted,
        "published": active_opportunities > 0,
    }
    current = next((key for key, _label in STEPS if not done[key]), None)
    if current is None:
        return None
    steps = [{"key": key, "label": label, "done": done[key], "current": key == current} for key, label in STEPS]
    hint = NEXT_HINTS[current]
    if current == "published" and not pending:  # it was published and is now closed/expired/removed: nothing is in review
        from django.utils.formats import date_format

        hint = (NEXT_HINTS["closed_wait"] % {"date": date_format(next_post_date())} if quota_reached
                else NEXT_HINTS["closed_post"])
    return {"steps": steps, "hint": hint, "done_count": sum(done.values()), "total": len(STEPS)}

