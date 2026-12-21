from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from apps.payouts.models import LedgerEntry, Payout, ReconciliationRun
from apps.payouts.services import paused_by_reconciliation
from apps.studies.views import StudyMixin


class PayoutSerializer(serializers.ModelSerializer[Payout]):
    class Meta:
        model = Payout
        fields = (
            "id",
            "interview_id",
            "amount_minor",
            "currency",
            "status",
            "reference",
            "reason",
            "created_at",
            "updated_at",
        )


class LedgerSerializer(serializers.Serializer[dict[str, Any]]):
    kind = serializers.CharField()
    amount_minor = serializers.IntegerField()
    entries = serializers.IntegerField()


class ReconciliationSerializer(serializers.ModelSerializer[ReconciliationRun]):
    class Meta:
        model = ReconciliationRun
        fields = ("id", "status", "checked", "mismatches", "resolved_at", "created_at")


class StudyPayoutsSerializer(serializers.Serializer[dict[str, Any]]):
    paused = serializers.BooleanField()
    ledger = LedgerSerializer(many=True)
    last_reconciliation = ReconciliationSerializer(allow_null=True)
    payouts = PayoutSerializer(many=True)


class StudyPayoutsView(StudyMixin, GenericAPIView[Any]):
    serializer_class = StudyPayoutsSerializer

    @extend_schema(operation_id="payouts_list")
    def get(self, request: Request, org_id: str, study_id: str) -> Response:
        study = self.study(study_id)
        payouts = Payout.objects.filter(organization=self.organization, study=study)
        ledger: dict[str, dict[str, int]] = {}
        entries = LedgerEntry.objects.filter(organization=self.organization, payout__study=study)
        for kind, amount in entries.values_list("kind", "amount_minor"):
            row = ledger.setdefault(kind, {"amount_minor": 0, "entries": 0})
            row["amount_minor"] += amount
            row["entries"] += 1
        body = {
            "paused": paused_by_reconciliation(),
            "ledger": [{"kind": k, **v} for k, v in sorted(ledger.items())],
            "last_reconciliation": ReconciliationRun.objects.order_by("-created_at").first(),
            "payouts": payouts.order_by("-created_at")[:500],
        }
        return Response(StudyPayoutsSerializer(body).data)
