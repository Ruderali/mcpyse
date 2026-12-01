"""Result serialisation, field-level redaction and size caps."""

from __future__ import annotations

import dataclasses
import datetime as _dt
import enum
import json
import re
from collections.abc import Iterable, Sequence
from re import Pattern
from typing import Any, Optional, Tuple

REDACTED = "[REDACTED]"

#: Field names redacted by default. Matched case-insensitively against the whole key,
#: after stripping ``-`` and ``_``.
DEFAULT_REDACT_KEYS: Tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "clientsecret",
    "apikey",
    "apisecret",
    "token",
    "accesstoken",
    "refreshtoken",
    "privatekey",
    "otpsecret",
    "totpsecret",
    "mfasecret",
    "recoverykey",
    "bitlockerkey",
    "authorization",
)


def _norm(key: str) -> str:
    return re.sub(r"[-_\s]", "", key).lower()


def to_jsonable(value: Any) -> Any:
    """Convert models (dataclasses), enums, dates, sets and secrets into JSON-safe values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    # mspcore.SecretString and similar: never serialise the secret.
    if type(value).__name__ == "SecretString" or hasattr(value, "get_secret_value"):
        return REDACTED
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, enum.Enum):
        return to_jsonable(value.value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return to_jsonable(value.to_dict())
    if hasattr(value, "__iter__") and not isinstance(value, (bytes, bytearray)):
        try:
            return [to_jsonable(v) for v in value]
        except TypeError:
            pass
    return str(value)


class Redactor:
    """Redact sensitive fields from tool arguments and results.

    Args:
        keys: Field names to redact (exact match after normalising case, ``-`` and ``_``).
            Defaults to :data:`DEFAULT_REDACT_KEYS`.
        patterns: Extra regexes matched against normalised keys.
        replacement: Value written in place of a redacted field.
    """

    def __init__(
        self,
        keys: Optional[Iterable[str]] = None,
        patterns: Sequence[str] = (),
        replacement: str = REDACTED,
    ) -> None:
        self.keys = {_norm(k) for k in (DEFAULT_REDACT_KEYS if keys is None else keys)}
        self.patterns: Tuple[Pattern[str], ...] = tuple(re.compile(p, re.I) for p in patterns)
        self.replacement = replacement

    def should_redact(self, key: str, extra: Iterable[str] = ()) -> bool:
        nk = _norm(key)
        if nk in self.keys or nk in {_norm(e) for e in extra}:
            return True
        return any(p.search(nk) for p in self.patterns)

    def redact(self, value: Any, extra: Iterable[str] = ()) -> Any:
        """Return a JSON-safe copy of ``value`` with sensitive fields replaced."""
        extra = tuple(extra)
        return self._walk(to_jsonable(value), extra)

    def _walk(self, value: Any, extra: Tuple[str, ...]) -> Any:
        if isinstance(value, dict):
            return {
                k: (self.replacement if self.should_redact(k, extra) else self._walk(v, extra))
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self._walk(v, extra) for v in value]
        return value


class NoRedaction(Redactor):
    """A redactor that only makes values JSON-safe (secrets are still never serialised)."""

    def __init__(self) -> None:
        super().__init__(keys=())

    def should_redact(self, key: str, extra: Iterable[str] = ()) -> bool:
        return False


def cap_result(value: Any, max_chars: Optional[int]) -> Tuple[Any, int, bool]:
    """Apply a result-size cap.

    Returns ``(value, size_in_chars, truncated)``. When a list result is too large it is cut
    down item by item; anything else is replaced by a truncated JSON string.
    """
    text = json.dumps(value, default=str)
    size = len(text)
    if max_chars is None or size <= max_chars:
        return value, size, False
    if isinstance(value, list):
        kept = list(value)
        while kept and len(json.dumps(kept, default=str)) > max_chars:
            kept.pop()
        return (
            {"items": kept, "truncated": True, "total_items": len(value), "returned": len(kept)},
            size,
            True,
        )
    return {"truncated": True, "preview": text[:max_chars]}, size, True
