"""Adapter for the UsageLog port: an append-only JSONL file, outside the repository."""
from __future__ import annotations

import os
from pathlib import Path

from model_router.adapters.private_files import make_private_dir, refuse_inside_repo
from model_router.domain.usage import CallRecord, LogWriteError
from model_router.domain.zones import RefusalCode


class JsonlUsageLog:
    def __init__(self, path: Path | str) -> None:
        self._path = refuse_inside_repo(path, RefusalCode.LOG_UNWRITABLE, "usage log")

    def append(self, record: CallRecord) -> None:
        data = (record.to_json_line() + "\n").encode("utf-8")
        try:
            make_private_dir(self._path.parent)
            fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                if os.write(fd, data) != len(data):
                    raise OSError("short write")
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError as error:
            raise LogWriteError(type(error).__name__) from None
