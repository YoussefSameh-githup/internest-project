"""One definition of a "verified candidate" for every Talent Pool count, search and badge (audit H-1).

A skill counts only when its status is `verified`: a passed challenge with no lagging sub-skill, reviewed freelance
work, a reviewed certificate or an accredited course. A high score alone never counts, because a student can score
70%+ and still fail on a lagging sub-skill. A candidate counts only when the student opted in to the Talent Pool and
the account is active.
"""
from django.db.models import Count
from django.utils.translation import gettext as _

from .models import StudentSkill

MIN_FILTER_GROUP = 3  # a skill held by fewer candidates is counted but not filterable: one result would be one person


def verified_skills():
    """Verified skills of active accounts (opted in or not): the base of every rule below."""
    return StudentSkill.objects.filter(status=StudentSkill.STATUS_VERIFIED, student__user__is_active=True)


def pool_skills():
    """Verified skills of candidates who opted in to the Talent Pool."""
    return verified_skills().filter(student__talent_pool_visible=True)


def pool_candidates():
    """Opted-in, active students with at least one verified skill."""
    from internest_core.models import StudentProfile

    return StudentProfile.objects.filter(talent_pool_visible=True, user__is_active=True,
                                         pk__in=verified_skills().values("student_id"))


def parse_id(value):
    """A positive int from a query parameter, else None (ASCII digits only: "²".isdigit() is True but int() fails)."""
    value = (value or "").strip()
    return int(value) if value.isascii() and value.isdigit() and 0 < len(value) <= 9 else None


def is_pool_eligible(profile) -> bool:
    """True if the student has a verified skill (opt-in is checked separately, so the profile can explain it)."""
    return verified_skills().filter(student=profile).exists()


def _via_labels():
    return dict(StudentSkill.VIA_CHOICES)


def pool_stats():
    """Real, current numbers for employers: candidates, per skill, per verification method."""
    skills = pool_skills()
    labels = _via_labels()
    per_skill = list(
        skills.values("skill_id", "skill__name").annotate(candidates=Count("student_id", distinct=True))
        .order_by("-candidates", "skill__name")
    )
    per_method = [
        {"via": row["verified_via"], "label": labels.get(row["verified_via"], _("Other review")), "skills": row["n"]}
        for row in skills.values("verified_via").annotate(n=Count("id")).order_by("-n", "verified_via")
    ]
    return {
        "candidates": pool_candidates().count(),
        "verified_skills": skills.count(),
        "per_skill": [{"id": r["skill_id"], "name": r["skill__name"], "candidates": r["candidates"],
                       "filterable": r["candidates"] >= MIN_FILTER_GROUP} for r in per_skill],
        "per_method": per_method,
    }
