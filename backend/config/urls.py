from django.urls import path

from apps.accounts.views import MemberListView, OrganizationDetailView, OrganizationListView
from apps.common.views import HealthView, ReadyView

urlpatterns = [
    path("healthz", HealthView.as_view(), name="healthz"),
    path("readyz", ReadyView.as_view(), name="readyz"),
    path("api/v1/orgs", OrganizationListView.as_view(), name="orgs"),
    path("api/v1/orgs/<uuid:org_id>", OrganizationDetailView.as_view(), name="org"),
    path("api/v1/orgs/<uuid:org_id>/members", MemberListView.as_view(), name="org-members"),
]
