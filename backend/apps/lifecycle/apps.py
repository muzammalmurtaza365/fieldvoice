from django.apps import AppConfig


class LifecycleConfig(AppConfig):
    name = "apps.lifecycle"

    def ready(self) -> None:
        from apps.lifecycle import handlers  # noqa: F401  registers outbox handlers
