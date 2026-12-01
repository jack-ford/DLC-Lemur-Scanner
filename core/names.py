"""Names given to IDs, saved to a JSON file so they survive restarts."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Optional

log = logging.getLogger("names")

MAX_NAME_LENGTH = 40


class NameBook:
    """Thread-safe mapping of ID -> name."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._names = self._load()
        # Starts from the clock so it never repeats across restarts, and goes up
        # by one on every change, so clients can tell when to refetch.
        self._revision = time.time_ns() // 1_000_000

    @property
    def version(self) -> int:
        with self._lock:
            return self._revision

    def all(self) -> dict[str, str]:
        with self._lock:
            return dict(self._names)

    def get(self, code: str) -> Optional[str]:
        with self._lock:
            return self._names.get(code)

    def set(self, code: str, name: str) -> Optional[str]:
        """Name an ID, or remove its name if `name` is blank. Returns the saved name."""
        name = " ".join(name.split())[:MAX_NAME_LENGTH]
        with self._lock:
            if name:
                self._names[code] = name
            else:
                self._names.pop(code, None)
            self._revision += 1
            self._save()
        return name or None

    def _load(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return {str(code): str(name) for code, name in raw.items()}
        except (ValueError, AttributeError) as error:
            log.warning("Ignoring unreadable names file %s: %s", self._path, error)
            return {}

    def _save(self) -> None:
        """Write atomically so a power cut can't leave a half-written file."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._names, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self._path)
