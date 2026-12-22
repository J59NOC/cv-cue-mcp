"""MAC addresses."""

from __future__ import annotations

import re

from ..errors import DomainError

_DIGITS = 12
# The grouping matters: 192.168.100.101 and fe80::1234:5678 also have 12 hex digits
_NOTATION = re.compile(
    r"[0-9A-F]{2}([-:. ]?)(?:[0-9A-F]{2}\1){4}[0-9A-F]{2}"      # AA:BB:CC:DD:EE:FF, AABBCCDDEEFF
    r"|[0-9A-F]{4}([-:.])[0-9A-F]{4}\2[0-9A-F]{4}"              # AABB.CCDD.EEFF
    r"|[0-9A-F]{6}[-:][0-9A-F]{6}",                             # AABBCC-DDEEFF
    re.IGNORECASE,
)


class MacAddress(str):
    """A valid MAC in CV-CUE's upper-case colon form. Safe to put in a URL path."""

    __slots__ = ()

    @staticmethod
    def is_valid(value: str) -> bool:
        """True for a 12-hex-digit MAC in any common notation (colons, dashes, dots or none)."""
        return _NOTATION.fullmatch(value.strip()) is not None

    @classmethod
    def parse(cls, value: str) -> MacAddress:
        if not cls.is_valid(value):
            raise DomainError(f"'{value}' is not a MAC address (expected 12 hex digits, e.g. AA:BB:CC:DD:EE:FF)")
        bare = re.sub(r"[-:. ]", "", value.strip()).upper()
        return cls(":".join(bare[i:i + 2] for i in range(0, _DIGITS, 2)))

    @classmethod
    def normalize(cls, value: str) -> str:
        """parse() for search patterns: input that isn't a full MAC is returned stripped and upper-cased."""
        return cls.parse(value) if cls.is_valid(value) else value.strip().upper()
