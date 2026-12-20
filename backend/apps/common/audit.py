from django.db import models

from apps.common.models import AuditEvent


def record(organization: models.Model, user: models.Model | None, action: str, target: str) -> None:
    """Who looked at or exported what. Never the content itself."""
    AuditEvent.objects.create(
        organization_id=organization.pk,
        user_id=user.pk if user else None,
        action=action,
        target=target,
    )
