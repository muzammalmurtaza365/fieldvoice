from django.urls import path

from apps.accounts.auth_views import CsrfView, MeView, SignInView, SignOutView, SignUpView
from apps.accounts.views import MemberListView, OrganizationDetailView, OrganizationListView
from apps.analysis.views import ExportView, FindingsView
from apps.common.views import HealthView, ReadyView
from apps.interviews.agent_api import AgentHangupView, AgentReplyView, AgentSessionView
from apps.interviews.views import CallView, OptOutView, ReplyView, SessionView, TranscriptView
from apps.lifecycle.views import DataSettingsView, DeleteParticipantView, DeletionListView
from apps.participants.views import ImportView, StudyParticipantsView
from apps.payouts.views import StudyPayoutsView
from apps.payouts.webhooks import PayoutWebhookView
from apps.studies.views import (
    CloseView,
    PublishView,
    StudyDetailView,
    StudyListView,
    SuggestionView,
)

org = "api/v1/orgs/<uuid:org_id>"
study = f"{org}/studies/<uuid:study_id>"

urlpatterns = [
    path("healthz", HealthView.as_view(), name="healthz"),
    path("readyz", ReadyView.as_view(), name="readyz"),
    path("api/v1/auth/csrf", CsrfView.as_view()),
    path("api/v1/auth/me", MeView.as_view()),
    path("api/v1/auth/sign-up", SignUpView.as_view()),
    path("api/v1/auth/sign-in", SignInView.as_view()),
    path("api/v1/auth/sign-out", SignOutView.as_view()),
    path("api/v1/orgs", OrganizationListView.as_view(), name="orgs"),
    path(org, OrganizationDetailView.as_view(), name="org"),
    path(f"{org}/members", MemberListView.as_view(), name="org-members"),
    path(f"{org}/studies", StudyListView.as_view()),
    path(study, StudyDetailView.as_view()),
    path(f"{study}/publish", PublishView.as_view()),
    path(f"{study}/close", CloseView.as_view()),
    path(f"{study}/suggestions", SuggestionView.as_view()),
    path(f"{study}/participants", StudyParticipantsView.as_view()),
    path(f"{study}/participants/import", ImportView.as_view()),
    path(f"{study}/interviews/<uuid:interview_id>", TranscriptView.as_view()),
    path(f"{study}/findings", FindingsView.as_view()),
    path(f"{study}/export.csv", ExportView.as_view()),
    path(f"{study}/interviews/<uuid:interview_id>/call", CallView.as_view()),
    path(f"{study}/payouts", StudyPayoutsView.as_view()),
    path(f"{org}/participants/<uuid:participant_id>/delete", DeleteParticipantView.as_view()),
    path(f"{org}/deletions", DeletionListView.as_view()),
    path(f"{org}/data-settings", DataSettingsView.as_view()),
    path("api/agent/v1/session", AgentSessionView.as_view()),
    path("api/agent/v1/reply", AgentReplyView.as_view()),
    path("api/agent/v1/hangup", AgentHangupView.as_view()),
    path("api/integrations/v1/payouts/webhook", PayoutWebhookView.as_view()),
    path("api/p/v1/interviews/<str:token>", SessionView.as_view()),
    path("api/p/v1/interviews/<str:token>/reply", ReplyView.as_view()),
    path("api/p/v1/interviews/<str:token>/opt-out", OptOutView.as_view()),
]
