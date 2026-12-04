from django.urls import path

from . import views, views_screening

urlpatterns = [
    path("startups/register/", views.startup_register, name="startup_register"),
    path("startups/company-profile/", views.company_profile, name="startup_company_profile"),
    path("startups/company-profile/edit/", views.company_profile_edit, name="startup_company_profile_edit"),
    path("startups/company-profile/logo/", views.company_logo_update, name="startup_logo_update"),
    path("app/opportunities/<int:internship_id>/screening-task/", views_screening.screening_task_edit, name="screening_task_edit"),
    path("app/applications/<int:app_id>/screening-task/", views_screening.screening_submit, name="screening_submit"),
    path("app/applicants/<int:app_id>/screening-score/", views_screening.screening_score, name="screening_score"),
    path("app/talent-pool/", views.talent_pool_search_view, name="talent_pool"),
    path("app/talent-pool/preview/", views.talent_pool_preview, name="talent_pool_preview"),
    path("app/talent-pool/candidate/<int:student_id>/", views.talent_pool_candidate, name="talent_pool_candidate"),
    path("app/talent-pool/invite/<int:student_id>/", views.talent_pool_invite, name="talent_pool_invite"),
]
