"""Renames phone to contact over six releases, the safe way.

1 phone only                          4 reads contact, still writes both
2 adds a required language column     5 forgets phone
3 adds contact, writes both           6 drops the phone column
"""

import os
import uuid

from django.db import models
from django.db.models import F, Q

from apps.common.backfill import BACKFILLS, Backfill

RELEASE = int(os.environ["RELEASE"])


class Item(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7)
    if RELEASE <= 4:
        phone = models.TextField(null=RELEASE == 4)
    if RELEASE >= 2:
        language = models.TextField(db_default="en")
    if RELEASE >= 3:
        contact = models.TextField(null=True)

    class Meta:
        if RELEASE >= 4:
            indexes = [models.Index(fields=["contact"], name="item_contact")]
            constraints = [
                models.CheckConstraint(condition=~Q(contact=""), name="item_contact_not_empty")
            ]

    def set_number(self, value):
        if RELEASE <= 4:
            self.phone = value
        if RELEASE >= 3:
            self.contact = value

    def get_number(self):
        return self.phone if RELEASE <= 3 else self.contact


if RELEASE in (3, 4):
    BACKFILLS["item_contact"] = Backfill(
        pending=lambda: Item.objects.filter(Q(contact__isnull=True) | ~Q(contact=F("phone"))),
        values={"contact": F("phone")},
        source=("rehearsal_item", "phone"),
        required=RELEASE == 4,
    )
