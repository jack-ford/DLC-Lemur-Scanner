"""Detected codes, newest first, saved to a JSON file so they survive restarts."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

log = logging.getLogger("history")


@dataclass(frozen=True)
class Detection:
    id: int
    code: str
    time: str  # ISO 8601, UTC

    def to_dict(self) -> dict:
        return asdict(self)


class DetectionHistory:
    """Thread-safe list of detections, capped at `max_entries`."""

    def __init__(self, path: Path, max_entries: int) -> None:
        self._path = path
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._entries = self._load()
        # Starts from the clock so it never repeats across restarts, and goes up
        # by one on every change, so clients can tell when to refetch.
        self._revision = time.time_ns() // 1_000_000

    @property
    def version(self) -> int:
        """Changes whenever the history changes."""
        with self._lock:
            return self._revision

    def entries(self) -> list[Detection]:
        with self._lock:
            return list(self._entries)

    def latest(self) -> Optional[Detection]:
        with self._lock:
            return self._entries[0] if self._entries else None

    def add(self, code: str) -> Detection:
        with self._lock:
            next_id = self._entries[0].id + 1 if self._entries else 1
            detection = Detection(
                id=next_id,
                code=code,
                time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
            self._entries = [detection, *self._entries][: self._max_entries]
            self._revision += 1
            self._save()
        return detection

    def clear(self) -> None:
        """Delete every detection, including from the file."""
        with self._lock:
            self._entries = []
            self._revision += 1
            self._save()

    def _load(self) -> list[Detection]:
        if not self._path.exists():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return [Detection(**entry) for entry in raw][: self._max_entries]
        except (ValueError, TypeError) as error:
            log.warning("Ignoring unreadable history file %s: %s", self._path, error)
            return []

    def _save(self) -> None:
        """Write atomically so a power cut can't leave a half-written file."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps([d.to_dict() for d in self._entries], indent=2),
                       encoding="utf-8")
        os.replace(tmp, self._path)
