"""Save and delete the caller's endpoint notes."""

from __future__ import annotations

import asyncio

from ..domain.catalog.notes import save_note
from ..domain.errors import NotFoundError
from .caller import CurrentCaller
from .outcome import Outcome
from .ports import CatalogProvider


class EndpointNotesService:
    def __init__(self, caller: CurrentCaller, catalog: CatalogProvider) -> None:
        self._caller = caller
        self._catalog = catalog

    async def save(self, method: str, path: str, note: str) -> Outcome:
        notes = self._caller().require_notes()
        method, text = method.upper().strip(), " ".join(note.split())
        catalog = self._catalog()
        if catalog is not None and (method, path) not in catalog:
            raise NotFoundError(
                f"{method} {path} is not in the API spec. Use the path template from cvcue_api_search.")
        saved = await asyncio.to_thread(save_note, notes, method, path, text)
        if saved is None:
            return Outcome({"duplicate": True}, "That note is already saved for this endpoint.")
        return Outcome({"id": saved["id"], "method": method, "path": path, "note": text},
                       f"Saved. cvcue_api_schema will show it for {method} {path}.")

    async def delete(self, note_id: str) -> Outcome:
        if not await asyncio.to_thread(self._caller().require_notes().delete, note_id.strip()):
            raise NotFoundError(f"No note with id {note_id}.")
        return Outcome({"deleted": note_id}, "Note deleted.")
