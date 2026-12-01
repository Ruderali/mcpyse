"""Access tiers for tools."""

from __future__ import annotations

from enum import IntEnum
from typing import Union


class Tier(IntEnum):
    """Access tier of a tool. Ordered: a server allows every tier up to its ``max_tier``.

    - ``READ``: reads data, no side effects.
    - ``WRITE``: creates or changes data.
    - ``HIGH_RISK``: removes access, isolates a device, deletes data or touches billing.
      High-risk tools never execute: calling one returns a proposed action for a human
      to approve.
    """

    READ = 0
    WRITE = 1
    HIGH_RISK = 2

    @classmethod
    def parse(cls, value: Union[str, int, Tier]) -> Tier:
        """Parse ``"read"``, ``"write"``, ``"high_risk"`` (or ``"high-risk"``), an int, or a Tier."""
        if isinstance(value, Tier):
            return value
        if isinstance(value, int):
            return cls(value)
        key = str(value).strip().lower().replace("-", "_")
        try:
            return cls[key.upper()]
        except KeyError:
            raise ValueError(f"Unknown tier: {value!r}") from None

    @property
    def label(self) -> str:
        return self.name.lower()


TierLike = Union[str, int, Tier]

# Method-name prefixes used to guess a tier when nothing explicit is configured.
READ_PREFIXES = ("get_", "list_", "search_", "find_", "iter_", "count_", "query_", "describe_")
WRITE_PREFIXES = ("create_", "update_", "add_", "set_", "patch_", "upsert_", "assign_", "post_")
HIGH_RISK_PREFIXES = (
    "delete_",
    "remove_",
    "revoke_",
    "disable_",
    "isolate_",
    "contain_",
    "wipe_",
    "terminate_",
    "offboard_",
    "reset_",
    "purge_",
)


def infer_tier(method_name: str) -> Tier:
    """Guess a tier from a method name. Unknown verbs are treated as high risk (fail closed)."""
    name = method_name.lower()
    if name.startswith(HIGH_RISK_PREFIXES):
        return Tier.HIGH_RISK
    if name.startswith(WRITE_PREFIXES):
        return Tier.WRITE
    if name.startswith(READ_PREFIXES):
        return Tier.READ
    return Tier.HIGH_RISK
