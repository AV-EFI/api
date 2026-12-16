"""Canonical JSON serialisation shared by storage and digests."""

import json
from typing import Any


def dumps(value: Any) -> str:
    """Return canonical JSON: compact, sorted and UTF-8 friendly."""
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def dumpb(value: Any) -> bytes:
    """Return canonical JSON encoded as UTF-8."""
    return dumps(value).encode("utf-8")
