from django.apps import AppConfig


class ParticipantsConfig(AppConfig):
    name = "apps.participants"

    def ready(self) -> None:
        from apps.participants import backfills  # noqa: F401  registers the backfills
