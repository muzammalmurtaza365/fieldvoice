import csv
from collections import Counter, defaultdict
from collections.abc import Iterator
from typing import Any

from django.http import StreamingHttpResponse
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from apps.analysis.models import AnalysisRun, Evidence, Theme
from apps.analysis.serializers import FindingsSerializer
from apps.analysis.services import MIN_GROUP, request_run
from apps.common import audit
from apps.interviews.models import Answer, Interview
from apps.studies.views import StudyMixin


class FindingsView(StudyMixin, GenericAPIView[Any]):
    serializer_class = FindingsSerializer

    @extend_schema(operation_id="findings_retrieve")
    def get(self, request: Request, org_id: str, study_id: str) -> Response:
        study = self.study(study_id)
        org = self.organization
        run = (
            AnalysisRun.objects.filter(organization=org, study=study)
            .order_by("-created_at")
            .first()
        )
        done = (
            AnalysisRun.objects.filter(organization=org, study=study, status="done")
            .order_by("-created_at")
            .first()
        )
        themes, hidden = [], 0
        if done:
            for theme in Theme.objects.filter(organization=org, run=done).order_by(
                "-interview_count"
            ):
                if theme.interview_count < MIN_GROUP:
                    hidden += 1
                    continue
                evidence = Evidence.objects.filter(organization=org, theme=theme).select_related(
                    "turn__attempt"
                )
                themes.append(
                    {
                        "question_id": theme.question_id,
                        "title": theme.title,
                        "summary": theme.summary,
                        "interview_count": theme.interview_count,
                        "evidence": [
                            {
                                "quote": e.quote,
                                "interview_id": e.turn.attempt.interview_id,
                                "turn_sequence": e.turn.sequence,
                            }
                            for e in evidence
                        ],
                    }
                )
        scales: dict[str, Counter[int]] = defaultdict(Counter)
        choices: dict[str, Counter[str]] = defaultdict(Counter)
        completed = Interview.objects.filter(organization=org, study=study, status="completed")
        for answer in Answer.objects.filter(organization=org, interview__in=completed):
            if "number" in answer.value:
                scales[answer.question_id][answer.value["number"]] += 1
            if "choice" in answer.value:
                choices[answer.question_id][answer.value["choice"]] += 1
        interview_count = completed.count()
        if interview_count < MIN_GROUP:
            # Counts from a handful of interviews can point to one person.
            scales, choices = defaultdict(Counter), defaultdict(Counter)
        version = study.latest_version()
        body = {
            "status": run.status if run else None,
            "questions": version.questions if version else [],
            "interview_count": interview_count,
            "hidden_small_groups": hidden,
            "themes": themes,
            "scales": {k: dict(v) for k, v in scales.items()},
            "choices": {k: dict(v) for k, v in choices.items()},
        }
        return Response(FindingsSerializer(body).data)

    @extend_schema(
        operation_id="findings_refresh",
        request=None,
        responses={202: inline_serializer("AnalysisStarted", {"status": serializers.CharField()})},
    )
    def post(self, request: Request, org_id: str, study_id: str) -> Response:
        """Analyse the completed interviews. Asking twice for the same answers does nothing."""
        run = request_run(self.study(study_id))
        return Response({"status": run.status}, status=202)


class Echo:
    def write(self, value: str) -> str:
        return value


class ExportView(StudyMixin, GenericAPIView[Any]):
    @extend_schema(
        operation_id="answers_export",
        responses={(200, "text/csv"): OpenApiResponse(description="One row per interview")},
    )
    def get(self, request: Request, org_id: str, study_id: str) -> StreamingHttpResponse:
        study = self.study(study_id)
        org = self.organization
        audit.record(org, request.user, "answers.exported", str(study.id))  # type: ignore[arg-type]
        version = study.latest_version()
        questions = version.questions if version else []
        interviews = Interview.objects.filter(organization=org, study=study, status="completed")

        def rows() -> Iterator[str]:
            writer = csv.writer(Echo())
            yield writer.writerow(["interview_id", "completed_at", *(q["text"] for q in questions)])
            for interview in interviews.order_by("ended_at").iterator():
                answers = {
                    a.question_id: a.value
                    for a in Answer.objects.filter(organization=org, interview=interview)
                }
                yield writer.writerow(
                    [
                        interview.id,
                        interview.ended_at,
                        *(_cell(answers.get(q["id"])) for q in questions),
                    ]
                )

        response = StreamingHttpResponse(rows(), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="answers-{study.id}.csv"'
        return response


def _cell(value: dict[str, Any] | None) -> str:
    if not value:
        return ""
    cell = str(next(iter(value.values())))
    # Spreadsheets run cells that start with these as formulas.
    return "'" + cell if cell[:1] in ("=", "+", "-", "@") else cell
