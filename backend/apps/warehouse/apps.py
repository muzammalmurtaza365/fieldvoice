from django.apps import AppConfig


class WarehouseConfig(AppConfig):
    name = "apps.warehouse"

    def ready(self) -> None:
        from apps.warehouse import sync  # noqa: F401  registers the export handler
