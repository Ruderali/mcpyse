# API reference

All names below are importable from `mcpyse` unless a module is given.

## `Toolkit`

```python
Toolkit(client=None, *, name="mcpyse", max_tier="read", config=None, include=None,
        exclude=None, prefix="", redactor=None, approvals=None, audit=None,
        approver=None, max_result_chars=50_000, metadata=None)
```

| Method | Returns | Notes |
|---|---|---|
| `add_client(client, *, config, include, exclude, prefix)` | `list[ToolSpec]` | Discover `*Mixin` methods and `@tool` methods |
| `add_function(func, tier=None, *, name, description, redact, max_result_chars)` | `ToolSpec` | Register any callable |
| `tools()` | `list[ToolSpec]` | Tools at or below `max_tier` |
| `all_tools()` | `list[ToolSpec]` | Every registered tool |
| `get(name)` | `ToolSpec` | Raises `ToolNotFoundError` / `TierError` |
| `call(name, arguments=None, *, caller=None)` | `ToolResult` | Governed call; never raises for tool errors |
| `describe()` | `dict` | Name, tier, approver, metadata, tool inventory |

`config` values: a tier string, a dict of `tier`/`name`/`description`/`redact`/
`max_result_chars`, or `False`. Keys are method names or `"Mixin.method"`. `"*": False`
turns off auto-discovery.

## `ToolResult`

`tool`, `outcome` (`ok` | `error` | `denied` | `proposed`), `content`, `error`, `truncated`,
`proposal`, `ok` (property), `to_dict()`.

## `ToolSpec`

`name`, `tier`, `description`, `input_schema`, `func`, `source`, `redact`,
`max_result_chars`, `prepare_only`, `public_schema()`, `public_description()`.

## Tiers

`Tier.READ`, `Tier.WRITE`, `Tier.HIGH_RISK`; `Tier.parse(value)`;
`mcpyse.tiers.infer_tier(method_name)`.

## Decorators

- `@tool(tier=None, *, name=None, description=None, redact=(), max_result_chars=None)`
- `@exclude`

## Redaction

- `Redactor(keys=DEFAULT_REDACT_KEYS, patterns=(), replacement="[REDACTED]")`:
  `.redact(value, extra=())`, `.should_redact(key, extra=())`
- `NoRedaction()`: JSON conversion only (secrets are still never serialised)
- `mcpyse.redaction.to_jsonable(value)`, `mcpyse.redaction.cap_result(value, max_chars)`

## Approvals

- `ProposedAction` dataclass: `id`, `tool`, `arguments`, `caller`, `reason`, `approver`,
  `server`, `status`, `created_at`, `decided_by`, `decided_at`
- `ApprovalBackend` protocol: `submit(action)`, `get(action_id)`
- `InMemoryApprovalBackend`, `FileApprovalBackend(directory)`: plus `pending()` and
  `decide(action_id, approved, by)`

## Audit

- `AuditRecord`: `tool`, `tier`, `outcome`, `arguments`, `caller`, `server`, `duration_ms`,
  `result_chars`, `truncated`, `error`, `proposal_id`, `timestamp`
- `AuditLog(*sinks)`, `.add_sink(sink)`, `.record(rec)`
- Sinks: `JsonlFileSink(path)`, `MemorySink()`, `logging_sink(level)`, or any callable

## Export

`to_generic_tools(tk)`, `to_anthropic_tools(tk)`, `to_openai_tools(tk)`,
`handle_tool_call(tk, name, arguments, *, caller=None) -> str`

## `mcpyse.server` (needs the `mcp` extra)

- `build_server(toolkit, *, caller="mcp")`: low-level `mcp` `Server`
- `serve_stdio(toolkit)` / `serve_stdio_async(toolkit)`
- `http_app(toolkit, *, path="/mcp")`: Starlette app (streamable HTTP, stateless)
- `serve_http(toolkit, *, host, port, path)`: runs it with uvicorn
- Resource `mcpyse://server/metadata`: `Toolkit.describe()` as JSON

## Exceptions

`McpyseError` → `ToolNotFoundError`, `TierError`, `ValidationError`, `ConfigurationError`.

## CLI

`mcpyse serve module:attr [--transport stdio|http] [--host] [--port] [--max-tier]`
`mcpyse tools module:attr [--format describe|generic|anthropic|openai]`
