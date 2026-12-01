"""Posting quota for companies: one opportunity post per calendar month (universities are unlimited).

This is a supply rule, not a paid tier: nothing can be bought to lift it. Hiring features are decided in `entitlements.py`.
"""
from django.utils import timezone

from internest_core.models import PartnerInternshipSubmission

POSTS_PER_MONTH = 1
MAX_RESTORED_POSTS_PER_MONTH = 1  # owner decision 2026-11-19: a post closed with no applicants comes back, once a month


def posts_this_month(partner) -> int:
    """Posts used this calendar month (rejected submissions don't count).

    If the company closed an opportunity it published this month before anyone applied, that post comes back, at most
    MAX_RESTORED_POSTS_PER_MONTH times a month (so post → close → repost cannot be repeated to get unlimited posts).
    """
    start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = PartnerInternshipSubmission.objects.filter(partner=partner, submission_date__gte=start).exclude(status="Rejected").count()
    if not used:
        return 0
    from django.db.models import Count

    from internest_core.models import Internship

    unused_closed = (Internship.objects.closed().filter(partner=partner, created_at__gte=start)
                     .annotate(applicants=Count("application")).filter(applicants=0).count())
    return max(used - min(unused_closed, MAX_RESTORED_POSTS_PER_MONTH), 0)


def monthly_quota_reached(partner, posts: int | None = None) -> bool:
    """Companies get POSTS_PER_MONTH opportunity posts per calendar month; universities are unlimited.
    Pass `posts` when already counted for this request."""
    if partner is None or partner.is_academic:
        return False
    return (posts_this_month(partner) if posts is None else posts) >= POSTS_PER_MONTH
