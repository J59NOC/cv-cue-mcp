"""MAC addresses."""

from __future__ import annotations

from ..errors import DomainError

_DIGITS = 12
_HEX = set("0123456789ABCDEF")


def _bare(value: str) -> str:
    return "".join(ch for ch in value.strip() if ch not in ":-. ").upper()


class MacAddress(str):
    """A valid MAC in CV-CUE's upper-case colon form. Safe to put in a URL path."""

    __slots__ = ()

    @staticmethod
    def is_valid(value: str) -> bool:
        """True for a 12-hex-digit MAC in any common notation (colons, dashes, dots or none)."""
        bare = _bare(value)
        return len(bare) == _DIGITS and set(bare) <= _HEX

    @classmethod
    def parse(cls, value: str) -> MacAddress:
        if not cls.is_valid(value):
            raise DomainError(f"'{value}' is not a MAC address (expected 12 hex digits, e.g. AA:BB:CC:DD:EE:FF)")
        bare = _bare(value)
        return cls(":".join(bare[i:i + 2] for i in range(0, _DIGITS, 2)))

    @classmethod
    def normalize(cls, value: str) -> str:
        """parse() for search patterns: input that isn't a full MAC is returned stripped and upper-cased."""
        return cls.parse(value) if cls.is_valid(value) else value.strip().upper()
