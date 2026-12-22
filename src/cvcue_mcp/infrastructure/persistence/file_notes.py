"""Endpoint notes for the local server: a JSON file (CVCUE_NOTES_PATH, default ~/.cvcue-mcp/notes.json)."""

from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any


class FileNotes:
    """Notes in one local JSON file. Fine for a single user on one machine."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()
        self._lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (FileNotFoundError, ValueError):
            return []

    def _save(self, notes: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(notes, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def list(self, method: str, path: str) -> list[dict[str, Any]]:
        return [n for n in self._load() if n["method"] == method and n["path"] == path]

    def count(self, method: str | None = None, path: str | None = None) -> int:
        return len([n for n in self._load()
                    if method is None or (n["method"] == method and n["path"] == path)])

    def add(self, method: str, path: str, note: str) -> dict[str, Any]:
        with self._lock:
            notes = self._load()
            rec = {"id": "n_" + secrets.token_urlsafe(6), "method": method, "path": path,
                   "note": note, "created_at": time.time()}
            notes.append(rec)
            self._save(notes)
            return rec

    def delete(self, note_id: str) -> bool:
        with self._lock:
            notes = self._load()
            keep = [n for n in notes if n["id"] != note_id]
            if len(keep) == len(notes):
                return False
            self._save(keep)
            return True
