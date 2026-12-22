"""Endpoint note tools."""

from typing import Annotated

from pydantic import Field

from ....application.endpoint_notes import EndpointNotesService
from ....application.outcome import Outcome
from ....domain.catalog.notes import NOTE_MAX, NOTE_MIN
from ..toolkit import Effect, Toolbox


def register(toolbox: Toolbox, notes: EndpointNotesService) -> None:
    tool = toolbox.group("Endpoint notes")

    @tool("Save endpoint note", Effect.SETTINGS)
    async def cvcue_save_endpoint_note(
        method: Annotated[str, Field(description="HTTP method of the endpoint")],
        path: Annotated[str, Field(description="Path template exactly as in the spec, e.g. '/manageddevices/aps'")],
        note: Annotated[str, Field(description=(
            f"The quirk, {NOTE_MIN}-{NOTE_MAX} characters. No secrets or personal data."
        ))],
    ) -> Outcome:
        """
        Record a quirk you proved while calling a CV-CUE endpoint (a required parameter the
        spec doesn't mark, a misleading field, an error and its fix) so cvcue_api_schema
        shows it next time. Save only facts you verified against the live API, never guesses,
        secrets or customer data. Limits: 10 notes per endpoint, 300 in total.
        """
        return await notes.save(method, path, note)

    @tool("Delete endpoint note", Effect.SETTINGS)
    async def cvcue_delete_endpoint_note(
        note_id: Annotated[str, Field(description="Note id, as shown by cvcue_api_schema")],
    ) -> Outcome:
        """Delete one of your endpoint notes (for example, one that turned out to be wrong)."""
        return await notes.delete(note_id)
