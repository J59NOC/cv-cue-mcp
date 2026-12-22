"""Parameters that mean the same in every tool."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from ...application.paging import MAX_PAGE_SIZE

LocationScope = Annotated[int | None, Field(description="Scope to a location subtree")]
Hours = Annotated[float, Field(description="Look-back window in hours", gt=0)]
Start = Annotated[int, Field(description="0-based record offset", ge=0)]
PageSize = Annotated[int, Field(description="Records per page", ge=1, le=MAX_PAGE_SIZE)]
Confirm = Annotated[bool, Field(description="Must be true to proceed")]
ConfirmToken = Annotated[str | None, Field(description=(
    "Only when write guard asked for it: the confirm_token from the preview, "
    "sent after the user approved. Leave empty otherwise."))]
