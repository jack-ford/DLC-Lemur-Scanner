"""ID -> name, saved to json"""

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
    """thread safe ID -> name"""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._names = self._load()
        # seeded from clock so it doesnt repeat across restarts, +1 per change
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
        """set name, blank removes it. returns saved name"""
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
        """atomic write"""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._names, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self._path)
