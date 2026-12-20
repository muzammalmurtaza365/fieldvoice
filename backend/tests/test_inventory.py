from pathlib import Path

from django.apps import apps

from apps.common.inventory import INVENTORY


def test_every_column_is_in_the_data_inventory() -> None:
    own = [c for c in apps.get_app_configs() if "site-packages" not in Path(c.path).parts]
    missing = []
    for config in own:
        for model in config.get_models():
            listed = INVENTORY.get(model._meta.label, {})
            for field in model._meta.concrete_fields:
                if field.name not in listed:
                    missing.append(f"{model._meta.label}.{field.name}")
    assert missing == [], "Add these to apps/common/inventory.py"
