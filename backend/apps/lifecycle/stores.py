"""Stores outside PostgreSQL that can hold a participant's data, each behind a small interface."""

import json
import os
import shutil
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils import timezone


class LocalRecordings:
    """Recordings under RECORDINGS_DIR/<organization>/<interview>/. Production mounts a bucket."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or settings.RECORDINGS_DIR

    def _folder(self, organization_id: str, interview_id: str) -> Path:
        return self.root / organization_id / interview_id

    def delete(self, organization_id: str, interview_id: str) -> None:
        shutil.rmtree(self._folder(organization_id, interview_id), ignore_errors=True)

    def count(self, organization_id: str, interview_id: str) -> int:
        folder = self._folder(organization_id, interview_id)
        return sum(1 for p in folder.rglob("*") if p.is_file()) if folder.exists() else 0


class DeletionLog:
    """Append-only record of deletions, kept outside the database.

    After a backup is restored, `replay_deletions` deletes everyone in this log again, so a
    restore can never bring a deleted person back. Holds ids only.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or settings.DELETION_LOG

    def append(self, entry: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({**entry, "logged_at": timezone.now().isoformat()}) + "\n"
        # O_APPEND writes of one short line are atomic, so two workers never interleave.
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line.encode())
            os.fsync(fd)
        finally:
            os.close(fd)

    def contains(self, request_id: str) -> bool:
        return any(e["request_id"] == request_id for e in self.entries())

    def entries(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]
