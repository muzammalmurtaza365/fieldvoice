from django.apps import AppConfig


class PayoutsConfig(AppConfig):
    name = "apps.payouts"

    def ready(self) -> None:
        from apps.payouts import handlers  # noqa: F401  registers outbox handlers
