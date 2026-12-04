from django.contrib import admin, messages
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from internest_core.admin_base import INFO, OK, ModelAdmin, flag_badge, status_badge

from .models import CompanyProfile, PendingCompanyProfile


@admin.action(description="✅ Approve & verify selected startups")
def approve_startups(modeladmin, request, queryset):
    count = 0
    for profile in queryset.select_related("partner"):
        partner = profile.partner
        if not partner.is_fully_verified:
            partner.is_fully_verified = True
            partner.save(update_fields=["is_fully_verified"])
            partner.calculate_completion()  # verified partners are 100% → can post opportunities
            profile.verified_at = timezone.now()
            profile.save(update_fields=["verified_at"])
            count += 1
    modeladmin.message_user(request, f"{count} startup(s) verified. They can now post opportunities and use the Founders Network.", messages.SUCCESS)


@admin.action(description="Revoke verification")
def revoke_verification(modeladmin, request, queryset):
    for profile in queryset.select_related("partner"):
        profile.partner.is_fully_verified = False
        profile.partner.save(update_fields=["is_fully_verified"])
        profile.partner.calculate_completion()
    queryset.update(verified_at=None)


@admin.action(description="Mark identity change as reviewed")
def clear_identity_flag(modeladmin, request, queryset):
    queryset.update(identity_changed_at=None, previous_company_name="")


class _Base(ModelAdmin):
    list_display = ("company", "industry", "founded_year", "website", "owner_email", "verified", "identity_changed_at", "submitted_at")
    list_filter = ("partner__is_fully_verified", "industry", ("identity_changed_at", admin.EmptyFieldListFilter))
    search_fields = ("partner__company_name", "partner__user__email", "description")
    readonly_fields = ("submitted_at", "verified_at", "identity_changed_at", "previous_company_name")
    actions = [approve_startups, revoke_verification, clear_identity_flag]

    @admin.display(ordering="partner__company_name", description="Company")
    def company(self, obj):
        return obj.partner.company_name

    @admin.display(description="Website")
    def website(self, obj):
        return obj.partner.official_website or "—"

    @admin.display(description="Owner email")
    def owner_email(self, obj):
        return obj.partner.user.email

    @flag_badge(_("Verified"), _("Verified"), _("Pending"))
    def verified(self, obj):
        return obj.partner.is_fully_verified


@admin.register(CompanyProfile)
class CompanyProfileAdmin(_Base):
    pass


@admin.register(PendingCompanyProfile)
class PendingCompanyProfileAdmin(_Base):
    actions = [approve_startups]

    def get_queryset(self, request):
        return super().get_queryset(request).filter(partner__is_fully_verified=False).order_by("submitted_at")



from .models import FoundingSeat, HiringPass, PromoCode, ProUpgradeRequest  # noqa: E402


class RetiredRecordAdmin(ModelAdmin):
    """Company payments were removed: these rows are historical records only, kept until the owner approves the cleanup
    migration. Nothing can be added, changed, activated or deleted from here."""

    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ProUpgradeRequest)
class ProUpgradeRequestAdmin(RetiredRecordAdmin):
    list_display = ("partner", "product", "status", "final_price", "currency", "gateway", "created_at", "activated_at")
    list_filter = ("product", "status")
    search_fields = ("partner__company_name",)


@admin.register(HiringPass)
class HiringPassAdmin(RetiredRecordAdmin):
    list_display = ("partner", "internship", "source", "starts_at", "expires_at")


@admin.register(PromoCode)
class PromoCodeAdmin(RetiredRecordAdmin):
    list_display = ("code", "discount_percent", "is_active", "valid_until", "times_used", "max_uses")


@admin.register(FoundingSeat)
class FoundingSeatAdmin(RetiredRecordAdmin):
    list_display = ("number", "partner", "claimed_at", "feedback_at")


from .models import TalentInvitation  # noqa: E402


@admin.register(TalentInvitation)
class TalentInvitationAdmin(ModelAdmin):
    list_display = ("partner", "student", "internship", "status_col", "created_at")
    list_filter = ("status", "created_at")
    status_col = status_badge("status", {TalentInvitation.STATUS_ACCEPTED: OK, TalentInvitation.STATUS_PENDING: INFO})
    search_fields = ("partner__company_name", "student__user__username", "internship__title")
    raw_id_fields = ("partner", "student", "internship")


from .models import ScreeningSubmission, ScreeningTask  # noqa: E402


@admin.register(ScreeningTask)
class ScreeningTaskAdmin(ModelAdmin):
    list_display = ("internship", "title", "required", "pass_mark", "due_days", "created_at")
    search_fields = ("internship__title", "internship__partner__company_name", "title")
    readonly_fields = ("created_at", "updated_at")


@admin.register(ScreeningSubmission)
class ScreeningSubmissionAdmin(ModelAdmin):
    """Read-only for staff: the company scores answers on the applicant page."""

    list_display = ("task", "application", "status", "total_pct", "similarity_flag", "submitted_at", "reviewed_at")
    list_filter = ("status", "similarity_flag")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
