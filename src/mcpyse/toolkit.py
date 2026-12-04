"""Tool registry and the governed call path (tiers, gating, redaction, audit)."""

from __future__ import annotations

import inspect
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Union

from mcpyse.approvals import ApprovalBackend, InMemoryApprovalBackend, ProposedAction
from mcpyse.audit import AuditLog, AuditRecord
from mcpyse.decorators import ToolOptions, get_options
from mcpyse.exceptions import ConfigurationError, TierError, ToolNotFoundError, ValidationError
from mcpyse.redaction import Redactor, cap_result
from mcpyse.schema import build_input_schema, parse_docstring
from mcpyse.tiers import Tier, TierLike, infer_tier

#: Extra argument added to high-risk tools so the agent can say why it wants the action.
REASON_ARG = "reason"

ConfigValue = Union[None, bool, str, int, Tier, Mapping[str, Any]]


@dataclass
class ToolSpec:
    """One registered tool."""

    name: str
    tier: Tier
    description: str
    input_schema: Dict[str, Any]
    func: Callable[..., Any]
    source: str = ""
    redact: Sequence[str] = field(default_factory=tuple)
    max_result_chars: Optional[int] = None

    @property
    def prepare_only(self) -> bool:
        return self.tier is Tier.HIGH_RISK

    def public_schema(self) -> Dict[str, Any]:
        """Input schema as shown to the model (adds ``reason`` to high-risk tools)."""
        if not self.prepare_only or REASON_ARG in self.input_schema.get("properties", {}):
            return self.input_schema
        schema = dict(self.input_schema)
        props = dict(schema.get("properties", {}))
        props[REASON_ARG] = {
            "type": "string",
            "description": "Why this action is needed. Shown to the human approver.",
        }
        schema["properties"] = props
        return schema

    def public_description(self) -> str:
        if self.prepare_only:
            return (
                "[PREPARE-ONLY: returns a proposed action for human approval; "
                "does not execute] " + self.description
            )
        return self.description


@dataclass
class ToolResult:
    """Outcome of :meth:`Toolkit.call`.

    Attributes:
        tool: Tool name.
        outcome: ``ok``, ``error``, ``denied`` or ``proposed``.
        content: Redacted, size-capped result (``ok``) or the proposed action (``proposed``).
        error: Error message for ``error`` / ``denied``.
        truncated: True when the result-size cap cut the content.
    """

    tool: str
    outcome: str
    content: Any = None
    error: Optional[str] = None
    truncated: bool = False
    proposal: Optional[ProposedAction] = None

    @property
    def ok(self) -> bool:
        return self.outcome in ("ok", "proposed")

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"tool": self.tool, "outcome": self.outcome}
        if self.outcome == "proposed" and self.proposal is not None:
            out["proposed_action"] = self.proposal.to_dict()
            out["message"] = (
                "This action is high risk and was NOT executed. It has been submitted for "
                "human approval."
            )
        elif self.content is not None:
            out["result"] = self.content
        if self.error:
            out["error"] = self.error
        if self.truncated:
            out["truncated"] = True
        return out


def _iter_mixin_methods(client: Any) -> Iterable[tuple]:
    """Yield ``(mixin_name, method_name, bound_method)`` for public methods on ``*Mixin`` bases.

    Methods decorated with ``@tool`` on any class are included too. When the client has no
    ``*Mixin`` class at all, falls back to every public method on its classes, so a plain
    client class works without being restructured.
    """
    mro = [c for c in type(client).__mro__ if c is not object]
    fallback = not any(c.__name__.endswith("Mixin") for c in mro)
    seen = set()
    for cls in mro:
        is_mixin = fallback or cls.__name__.endswith("Mixin")
        for attr, raw in vars(cls).items():
            if attr.startswith("_") or attr in seen:
                continue
            func = raw.__func__ if isinstance(raw, (staticmethod, classmethod)) else raw
            if not inspect.isfunction(func):
                continue
            opts = get_options(func)
            if not is_mixin and opts is None:
                continue
            seen.add(attr)
            yield cls.__name__, attr, getattr(client, attr)


def _merge_config(opts: Optional[ToolOptions], value: ConfigValue) -> Optional[ToolOptions]:
    """Combine decorator options with a registry config entry. ``None`` result = excluded."""
    base = opts or ToolOptions()
    if value is None:
        return None if base.exclude else base
    if value is False:
        return None
    if value is True:
        return ToolOptions(**{**vars(base), "exclude": False})
    if isinstance(value, (str, int, Tier)):
        return ToolOptions(**{**vars(base), "tier": Tier.parse(value), "exclude": False})
    if isinstance(value, Mapping):
        merged = dict(vars(base))
        merged["exclude"] = False
        for k, v in value.items():
            if k not in merged:
                raise ConfigurationError(f"Unknown tool option {k!r}")
            merged[k] = Tier.parse(v) if k == "tier" and v is not None else v
        return ToolOptions(**merged)
    raise ConfigurationError(f"Invalid tool config value: {value!r}")


class Toolkit:
    """A governed set of tools built from one or more API clients.

    Args:
        client: Optional client to register straight away (see :meth:`add_client`).
        name: Server / toolkit name, recorded in audit records and proposals.
        max_tier: Highest tier this instance exposes. ``high_risk`` tools are listed only when
            ``max_tier="high_risk"``, and even then they only ever prepare a proposed action.
        config: Per-method overrides, see :meth:`add_client`.
        include: Only register these method names (after discovery).
        exclude: Never register these method names.
        prefix: Prefix for tool names, e.g. ``"itglue_"``.
        redactor: Field redaction policy. Defaults to :class:`Redactor` with its default keys.
        approvals: Backend for proposed actions. Defaults to in-memory.
        audit: Audit log. Defaults to an :class:`AuditLog` with no sinks.
        approver: Named human (or queue) recorded on every proposed action.
        max_result_chars: Default result-size cap per call.
        metadata: Free-form metadata about this instance, e.g. ``{"owner": ...,
            "data_location": ...}``. Exposed by the MCP server and :meth:`describe`.
    """

    def __init__(
        self,
        client: Any = None,
        *,
        name: str = "mcpyse",
        max_tier: TierLike = Tier.READ,
        config: Optional[Mapping[str, ConfigValue]] = None,
        include: Optional[Iterable[str]] = None,
        exclude: Optional[Iterable[str]] = None,
        prefix: str = "",
        redactor: Optional[Redactor] = None,
        approvals: Optional[ApprovalBackend] = None,
        audit: Optional[AuditLog] = None,
        approver: Optional[str] = None,
        max_result_chars: Optional[int] = 50_000,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self.name = name
        self.max_tier = Tier.parse(max_tier)
        self.redactor = redactor if redactor is not None else Redactor()
        self.approvals: ApprovalBackend = approvals or InMemoryApprovalBackend()
        self.audit = audit or AuditLog()
        self.approver = approver
        self.max_result_chars = max_result_chars
        self.metadata: Dict[str, Any] = dict(metadata or {})
        self._tools: Dict[str, ToolSpec] = {}
        if client is not None:
            self.add_client(client, config=config, include=include, exclude=exclude, prefix=prefix)

    # ------------------------------------------------------------------ registration

    def add_client(
        self,
        client: Any,
        *,
        config: Optional[Mapping[str, ConfigValue]] = None,
        include: Optional[Iterable[str]] = None,
        exclude: Optional[Iterable[str]] = None,
        prefix: str = "",
    ) -> List[ToolSpec]:
        """Register a client's ``*Mixin`` methods (and any ``@tool``-decorated methods).

        If the client has no ``*Mixin`` classes, its public methods are discovered instead,
        with the same include / exclude / config and tier-inference rules.

        ``config`` maps a method name (or ``"SomeMixin.method"``) to one of:

        - a tier (``"read"``, ``"write"``, ``"high_risk"``),
        - a dict of :class:`~mcpyse.decorators.ToolOptions` fields
          (``tier``, ``name``, ``description``, ``redact``, ``max_result_chars``),
        - ``False`` to leave the method out.

        A key of ``"*"`` with value ``False`` turns off discovery, so only methods named in
        ``config`` or decorated with ``@tool`` are registered.

        Tiers not set by the decorator or config are inferred from the method name
        (``get_``/``list_`` read, ``create_``/``update_`` write, ``delete_`` and unknown
        verbs high risk).
        """
        config = dict(config or {})
        discover_all = config.pop("*", True) is not False
        include_set = set(include) if include is not None else None
        exclude_set = set(exclude or ())
        added = []
        for mixin, attr, bound in _iter_mixin_methods(client):
            if include_set is not None and attr not in include_set:
                continue
            if attr in exclude_set:
                continue
            key = f"{mixin}.{attr}" if f"{mixin}.{attr}" in config else attr
            entry = config.get(key)
            decorated = get_options(bound)
            if not discover_all and key not in config and decorated is None:
                continue
            opts = _merge_config(decorated, entry)
            if opts is None:
                continue
            added.append(self._register(bound, opts, prefix=prefix, source=f"{mixin}.{attr}"))
        return added

    def add_function(
        self,
        func: Callable[..., Any],
        tier: Optional[TierLike] = None,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        redact: Sequence[str] = (),
        max_result_chars: Optional[int] = None,
    ) -> ToolSpec:
        """Register a single callable as a tool."""
        opts = get_options(func) or ToolOptions()
        opts = ToolOptions(
            tier=Tier.parse(tier) if tier is not None else opts.tier,
            name=name or opts.name,
            description=description or opts.description,
            redact=tuple(redact) or tuple(opts.redact),
            max_result_chars=max_result_chars or opts.max_result_chars,
        )
        return self._register(func, opts, prefix="", source=getattr(func, "__qualname__", ""))

    def _register(
        self, func: Callable[..., Any], opts: ToolOptions, prefix: str, source: str
    ) -> ToolSpec:
        method_name = getattr(func, "__name__", "tool")
        tool_name = prefix + (opts.name or method_name)
        if tool_name in self._tools:
            raise ConfigurationError(f"Duplicate tool name {tool_name!r}")
        summary, _ = parse_docstring(func.__doc__ or "")
        spec = ToolSpec(
            name=tool_name,
            tier=opts.tier if opts.tier is not None else infer_tier(method_name),
            description=opts.description or summary or method_name.replace("_", " "),
            input_schema=build_input_schema(func),
            func=func,
            source=source,
            redact=tuple(opts.redact),
            max_result_chars=opts.max_result_chars,
        )
        self._tools[tool_name] = spec
        return spec

    # ------------------------------------------------------------------ inspection

    def tools(self) -> List[ToolSpec]:
        """Tools visible at this instance's ``max_tier``."""
        return [t for t in self._tools.values() if t.tier <= self.max_tier]

    def all_tools(self) -> List[ToolSpec]:
        """Every registered tool regardless of tier."""
        return list(self._tools.values())

    def get(self, name: str) -> ToolSpec:
        spec = self._tools.get(name)
        if spec is None:
            raise ToolNotFoundError(name)
        if spec.tier > self.max_tier:
            raise TierError(
                f"Tool {name!r} is tier {spec.tier.label}; this server allows up to "
                f"{self.max_tier.label}"
            )
        return spec

    def describe(self) -> Dict[str, Any]:
        """Instance metadata plus a tool inventory (for a connector / platform register)."""
        return {
            "name": self.name,
            "max_tier": self.max_tier.label,
            "approver": self.approver,
            "metadata": self.metadata,
            "tools": [
                {"name": t.name, "tier": t.tier.label, "source": t.source} for t in self.tools()
            ],
        }

    # ------------------------------------------------------------------ calling

    def _bind(self, spec: ToolSpec, arguments: Mapping[str, Any]) -> Dict[str, Any]:
        allowed = set(spec.input_schema.get("properties", {}))
        unknown = set(arguments) - allowed
        if unknown:
            raise ValidationError(f"Unknown argument(s) for {spec.name}: {sorted(unknown)}")
        try:
            inspect.signature(spec.func).bind(**arguments)
        except TypeError as exc:
            raise ValidationError(f"{spec.name}: {exc}") from None
        return dict(arguments)

    def call(
        self,
        name: str,
        arguments: Optional[Mapping[str, Any]] = None,
        *,
        caller: Optional[str] = None,
    ) -> ToolResult:
        """Run a tool through the governance layer.

        Never raises for tool errors: they come back as ``ToolResult(outcome="error")``.
        Unknown or above-tier tools come back as ``outcome="denied"``.
        """
        arguments = dict(arguments or {})
        started = time.perf_counter()
        spec = self._tools.get(name)
        tier_label = spec.tier.label if spec else "unknown"

        def audit(outcome: str, **kw: Any) -> None:
            self.audit.record(
                AuditRecord(
                    tool=name,
                    tier=tier_label,
                    outcome=outcome,
                    arguments=self.redactor.redact(arguments, spec.redact if spec else ()),
                    caller=caller,
                    server=self.name,
                    duration_ms=round((time.perf_counter() - started) * 1000, 3),
                    **kw,
                )
            )

        try:
            spec = self.get(name)
        except (ToolNotFoundError, TierError) as exc:
            msg = str(exc) if isinstance(exc, TierError) else f"Unknown tool {name!r}"
            audit("denied", error=msg)
            return ToolResult(tool=name, outcome="denied", error=msg)

        if spec.prepare_only:
            reason = (
                arguments.pop(REASON_ARG, None)
                if REASON_ARG not in spec.input_schema.get("properties", {})
                else None
            )
            try:
                self._bind(spec, arguments)
            except ValidationError as exc:
                audit("error", error=str(exc))
                return ToolResult(tool=name, outcome="error", error=str(exc))
            proposal = self.approvals.submit(
                ProposedAction(
                    tool=name,
                    arguments=self.redactor.redact(arguments, spec.redact),
                    caller=caller,
                    reason=reason,
                    approver=self.approver,
                    server=self.name,
                )
            )
            audit("proposed", proposal_id=proposal.id)
            return ToolResult(tool=name, outcome="proposed", proposal=proposal)

        try:
            kwargs = self._bind(spec, arguments)
            raw = spec.func(**kwargs)
        except Exception as exc:  # surface to the model, never crash the server
            err = f"{type(exc).__name__}: {exc}"
            audit("error", error=err)
            return ToolResult(tool=name, outcome="error", error=err)

        clean = self.redactor.redact(raw, spec.redact)
        cap = spec.max_result_chars if spec.max_result_chars is not None else self.max_result_chars
        content, size, truncated = cap_result(clean, cap)
        audit("ok", result_chars=size, truncated=truncated)
        return ToolResult(tool=name, outcome="ok", content=content, truncated=truncated)
