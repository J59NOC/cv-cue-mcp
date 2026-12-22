"""
Endpoint notes: short quirks Claude records about a CV-CUE endpoint so they come
back on later cvcue_api_schema lookups. Stored per user (hosted) or in a local
JSON file.
"""

from __future__ import annotations

from typing import Any, Protocol

from ..errors import DomainError

NOTE_MIN, NOTE_MAX, NOTES_PER_ENDPOINT, NOTES_TOTAL = 5, 500, 10, 300


class NotesRepository(Protocol):
    """One owner's notes."""

    def list(self, method: str, path: str) -> list[dict[str, Any]]: ...
    def count(self, method: str | None = None, path: str | None = None) -> int: ...
    def add(self, method: str, path: str, note: str) -> dict[str, Any]: ...
    def delete(self, note_id: str) -> bool: ...


def save_note(notes: NotesRepository, method: str, path: str, text: str) -> dict[str, Any] | None:
    """Add a note within the limits. None if the same note is already there."""
    if not NOTE_MIN <= len(text) <= NOTE_MAX:
        raise DomainError(f"A note must be {NOTE_MIN}-{NOTE_MAX} characters (got {len(text)}).")
    if any(n["note"].lower() == text.lower() for n in notes.list(method, path)):
        return None
    if notes.count(method, path) >= NOTES_PER_ENDPOINT:
        raise DomainError(f"{method} {path} already has {NOTES_PER_ENDPOINT} notes. Delete one first.")
    if notes.count() >= NOTES_TOTAL:
        raise DomainError(f"You have {NOTES_TOTAL} notes, the maximum. Delete some first.")
    return notes.add(method, path, text)
