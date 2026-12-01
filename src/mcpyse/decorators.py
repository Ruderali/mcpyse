"""The ``@tool`` decorator: annotate mixin methods in place."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, TypeVar

from mcpyse.tiers import Tier, TierLike

F = TypeVar("F", bound=Callable[..., Any])

ATTR = "__mcpyse_tool__"


@dataclass
class ToolOptions:
    """Options attached to a method by ``@tool`` or supplied through a registry config."""

    tier: Optional[Tier] = None
    name: Optional[str] = None
    description: Optional[str] = None
    redact: Sequence[str] = field(default_factory=tuple)
    max_result_chars: Optional[int] = None
    exclude: bool = False


def tool(
    tier: Optional[TierLike] = None,
    *,
    name: Optional[str] = None,
    description: Optional[str] = None,
    redact: Sequence[str] = (),
    max_result_chars: Optional[int] = None,
) -> Callable[[F], F]:
    """Mark a client method as an AI tool.

    Args:
        tier: ``"read"``, ``"write"`` or ``"high_risk"``. Inferred from the name if omitted.
        name: Tool name override. Defaults to the method name.
        description: Description override. Defaults to the docstring summary.
        redact: Extra field names to redact from this tool's results.
        max_result_chars: Per-tool result-size cap.

    Example:
        >>> class TicketsMixin:
        ...     @tool("write", redact=["contact_phone"])
        ...     def create_ticket(self, title: str) -> dict: ...
    """

    def wrap(func: F) -> F:
        setattr(
            func,
            ATTR,
            ToolOptions(
                tier=Tier.parse(tier) if tier is not None else None,
                name=name,
                description=description,
                redact=tuple(redact),
                max_result_chars=max_result_chars,
            ),
        )
        return func

    return wrap


def exclude(func: F) -> F:
    """Keep a public mixin method out of automatic discovery."""
    setattr(func, ATTR, ToolOptions(exclude=True))
    return func


def get_options(func: Callable[..., Any]) -> Optional[ToolOptions]:
    """Return the ``@tool`` options attached to a function or bound method, if any."""
    target = getattr(func, "__func__", func)
    opts = getattr(target, ATTR, None)
    return opts if isinstance(opts, ToolOptions) else None
