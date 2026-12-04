"""What a company may use. Internest has no company payments: every hiring feature is free.

Verification by our team is the only gate, and it is never bypassed:

    Every company account      company profile, monthly posting quota (tiers.py), verified pool numbers
    Verified company           + anonymous candidate summaries, full Talent Pool search, candidate profiles,
                                 invitations, applicant skill scores, evidence reports and screening tasks
                                 (opportunity features only for the company's OWN opportunities)

Universities keep their own flow and never get company features. Posting itself is gated separately by
`gate.posting_block_reason` (verification + a complete profile).
"""


def has_hiring_access(partner) -> bool:
    """Full hiring features: a company (not a university) that our team has verified."""
    return partner is not None and not partner.is_academic and bool(partner.is_fully_verified)


def covers(partner, internship) -> bool:
    """Hiring features for this opportunity: a verified company, and the opportunity is its own."""
    if internship is None or not has_hiring_access(partner):
        return False
    owner_id = getattr(internship, "partner_id", None)
    if owner_id is None:  # an id was passed
        from internest_core.models import Internship

        owner_id = Internship.objects.filter(pk=internship).values_list("partner_id", flat=True).first()
    return owner_id == partner.pk
