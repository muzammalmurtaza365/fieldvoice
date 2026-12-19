import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from apps.accounts.models import User

pytestmark = pytest.mark.django_db


def test_email_is_stored_lowercase_and_found_in_any_case() -> None:
    user = User.objects.create_user("Ada@Example.com", "a-long-password")
    assert user.email == "ada@example.com"
    assert User.objects.get_by_natural_key("ADA@example.com") == user
    assert user.check_password("a-long-password")


def test_duplicate_email_is_rejected() -> None:
    User.objects.create_user("ada@example.com", "a-long-password")
    with pytest.raises(ValidationError):
        User.objects.create_user("ADA@example.com", "a-long-password")


def test_database_rejects_mixed_case_email_even_if_code_is_bypassed() -> None:
    with pytest.raises(IntegrityError, match="user_email_lowercase"):
        User.objects.bulk_create([User(email="Ada@example.com", password="x")])
