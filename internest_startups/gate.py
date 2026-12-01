"""Startup onboarding gates: mandatory company profile, and verification before posting."""
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.urls import Resolver404, resolve

from internest_core import identity

# URL names a startup without a company profile may still reach.
PROFILE_GATE_ALLOWED = frozenset({
    "startup_company_profile", "startup_company_profile_edit", "logout", "set_language", "serve_media", "landing",
    "startup_register", "verify_experience", "experience_letter",
})
PROFILE_GATE_PREFIXES = ("/admin/", "/static/", "/i18n/", "/accounts/")


def startup_partner(user):
    """Non-academic partner account (startups/companies), else None."""
    partner = identity.partner_profile(user)
    return None if partner is None or partner.is_academic else partner


def needs_company_profile(partner) -> bool:
    return partner is not None and not hasattr(partner, "company_profile")


def posting_block_reason(partner):
    """Publish gate. Startups need BOTH (A) admin verification and (B) a 100% complete profile.
    Returns a user-facing error, or None when posting is allowed."""
    if partner is None:
        return _("You are not registered as a partner.")
    if partner.is_academic:  # universities keep their existing flow
        return None if partner.profile_completion_score >= 100 else _(
            "Your partner profile must be 100% complete to post opportunities.")
    if not partner.is_fully_verified:
        return _("Your startup is under review. You can post opportunities once an admin verifies it (within 24 hours).")
    if partner.profile_completion_score < 100:
        return _("Your profile is %(score)s%% complete. Complete it to 100%% to post opportunities.") % {
            "score": partner.profile_completion_score}
    return None


def can_post_opportunities(partner) -> bool:
    return posting_block_reason(partner) is None


class CompanyProfileGateMiddleware:
    """Startups must complete their company profile before using any other page."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        partner = startup_partner(request.user)
        if needs_company_profile(partner) and not self._allowed(request.path_info):
            return redirect("startup_company_profile_edit")
        return self.get_response(request)

    @staticmethod
    def _allowed(path):
        if path.startswith(PROFILE_GATE_PREFIXES):
            return True
        try:
            return resolve(path).url_name in PROFILE_GATE_ALLOWED
        except Resolver404:
            return False


def verified_company_required(view):
    """Verified companies only (no payment involved). Unverified companies go to the anonymous preview; non-companies get a 404."""
    from functools import wraps

    from django.contrib import messages
    from django.contrib.auth.decorators import login_required
    from django.http import Http404

    from .entitlements import has_hiring_access

    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        partner = startup_partner(request.user)
        if partner is None:
            raise Http404
        if not has_hiring_access(partner):
            messages.warning(request, _("The full Talent Pool opens once our team verifies your company."))
            return redirect("talent_pool_preview")
        request.partner = partner
        return view(request, *args, **kwargs)

    return wrapped
