"""Save and delete the caller's endpoint notes."""

from __future__ import annotations

from ..domain.catalog.notes import NotesRepository, save_note
from ..domain.errors import DomainError
from .outcome import Outcome
from .ports import CatalogProvider, NotesProvider


class EndpointNotesService:
    def __init__(self, catalog: CatalogProvider, notes: NotesProvider) -> None:
        self._catalog = catalog
        self._notes_provider = notes

    def _notes(self) -> NotesRepository:
        notes = self._notes_provider()
        if notes is None:
            raise DomainError("Endpoint notes need an account: sign in through OAuth (not a raw API key).")
        return notes

    def save(self, method: str, path: str, note: str) -> Outcome:
        notes = self._notes()
        method, text = method.upper().strip(), " ".join(note.split())
        catalog = self._catalog()
        if catalog is not None and (method, path) not in catalog:
            raise DomainError(
                f"{method} {path} is not in the API spec. Use the path template from cvcue_api_search.")
        saved = save_note(notes, method, path, text)
        if saved is None:
            return Outcome({"duplicate": True}, "That note is already saved for this endpoint.")
        return Outcome({"id": saved["id"], "method": method, "path": path, "note": text},
                       f"Saved. cvcue_api_schema will show it for {method} {path}.")

    def delete(self, note_id: str) -> Outcome:
        if not self._notes().delete(note_id.strip()):
            raise DomainError(f"No note with id {note_id}.")
        return Outcome({"deleted": note_id}, "Note deleted.")
