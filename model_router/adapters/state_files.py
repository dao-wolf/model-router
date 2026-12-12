"""Small adapters that keep state outside the repository: the clock, the hash key and the readiness record."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from model_router.adapters.private_files import make_private_dir, refuse_inside_repo
from model_router.domain.readiness import ReadinessRecord, ReadinessWriteError
from model_router.domain.zones import Refusal, RefusalCode

MIN_KEY_BYTES = 16


class SystemClock:
    def now(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class KeyedHasher:
    """HMAC-SHA256 with a key kept in a private file outside any repo, made on first use."""

    def __init__(self, key_path: Path | str) -> None:
        path = refuse_inside_repo(key_path, RefusalCode.LOG_UNWRITABLE, "hash key")
        if not path.exists():
            make_private_dir(path.parent)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(secrets.token_bytes(32))
        try:
            key = path.read_bytes()
        except OSError:
            raise Refusal(RefusalCode.LOG_UNWRITABLE, "the hash key cannot be read") from None
        if len(key) < MIN_KEY_BYTES:
            raise Refusal(RefusalCode.LOG_UNWRITABLE, "the hash key is too short")
        self._key = key

    def keyed_hash(self, text: str) -> str:
        return hmac.new(self._key, text.encode("utf-8"), hashlib.sha256).hexdigest()


class JsonReadinessStore:
    """One JSON file with the last readiness result per runner. A damaged file means no record, never ready."""

    def __init__(self, path: Path | str) -> None:
        self._path = refuse_inside_repo(path, RefusalCode.LOG_UNWRITABLE, "readiness record")

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def last(self, runner_id: str) -> ReadinessRecord | None:
        raw = self._load().get(runner_id)
        if not isinstance(raw, dict):
            return None
        fields = ("runner_id", "version", "status", "checked_at", "reason_code")
        if not all(isinstance(raw.get(name), str) for name in fields):
            return None
        return ReadinessRecord(**{name: raw[name] for name in fields})

    def save(self, record: ReadinessRecord) -> None:
        try:
            self._write(record)
        except OSError:
            raise ReadinessWriteError("the readiness record cannot be written") from None

    def _write(self, record: ReadinessRecord) -> None:
        data = self._load()
        data[record.runner_id] = {
            "runner_id": record.runner_id, "version": record.version, "status": record.status,
            "checked_at": record.checked_at, "reason_code": record.reason_code,
        }
        make_private_dir(self._path.parent)
        fd, temp = tempfile.mkstemp(dir=self._path.parent, prefix=".readiness-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, sort_keys=True)
            os.chmod(temp, 0o600)
            os.replace(temp, self._path)
        except OSError:
            if os.path.exists(temp):
                os.unlink(temp)
            raise
