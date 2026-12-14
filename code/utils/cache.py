"""Disk and in-memory JSON caching utilities."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Optional


class DiskCache:
    """Simple thread-safe JSON file cache keyed by deterministic SHA-256 hashes."""

    def __init__(self, cache_dir: Path, enabled: bool = True) -> None:
        self.cache_dir = cache_dir
        self.enabled = enabled
        self._lock = threading.Lock()
        self._mem: dict[str, Any] = {}
        if self.enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def make_key(namespace: str, payload: Any) -> str:
        raw = json.dumps({"ns": namespace, "payload": payload}, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, namespace: str, payload: Any) -> Optional[Any]:
        if not self.enabled:
            return None
        key = self.make_key(namespace, payload)
        with self._lock:
            if key in self._mem:
                return self._mem[key]
        path = self.cache_dir / f"{namespace}_{key}.json"
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                with self._lock:
                    self._mem[key] = data
                return data
            except Exception:
                return None
        return None

    def set(self, namespace: str, payload: Any, value: Any) -> None:
        if not self.enabled:
            return
        key = self.make_key(namespace, payload)
        with self._lock:
            self._mem[key] = value
        path = self.cache_dir / f"{namespace}_{key}.json"
        try:
            path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
