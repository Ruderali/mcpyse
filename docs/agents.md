# Using mcpyse with AI agents

This guide is for agents (and the people configuring them) that consume tools served by
`mcpyse`, and for coding agents asked to wrap a new client.

## As a tool consumer

- **Tiers.** Each server instance has a maximum tier. You only see tools at or below it.
  If a call comes back with `"outcome": "denied"`, the tool is unknown or above this
  server's tier; don't retry it.
- **PREPARE-ONLY tools.** Descriptions starting with `[PREPARE-ONLY ...]` are high-risk
  actions (deletes, access removal, isolation, billing). Calling one does **not** do the
  action. It returns `"outcome": "proposed"` with a `proposed_action.id`. Tell the user the
  action is awaiting approval by the named approver, quote the id, and stop. Fill in the
  optional `reason` argument with a short, factual justification: a human reads it.
- **Redaction.** Values shown as `[REDACTED]` are hidden on purpose. Don't try to recover
  them through other tools or ask the user to paste them.
- **Truncation.** `"truncated": true` means the result hit a size cap. Narrow the query
  (filters, page size) rather than paging blindly.
- **Errors.** `"outcome": "error"` carries the exception type and message from the
  underlying client, e.g. a not-found or validation error. Fix the arguments; don't loop.
- **Audit.** Every call, including denied and proposed ones, is logged with your caller id
  and redacted arguments.
- **Metadata.** Read the MCP resource `mcpyse://server/metadata` for the server's tier,
  owner, data location and tool inventory.

## Wrapping a new client (for coding agents)

1. Build a `Toolkit(client, name=..., max_tier=...)`. Start at `max_tier="read"`.
2. Run `mcpyse tools module:build --format describe` and review every inferred tier.
   Anything whose verb isn't recognised is `high_risk`; downgrade it explicitly in `config`
   only when it's genuinely safe.
3. Add `config` entries with `False` for methods an AI should never see (raw dumps,
   credential reveal, bulk export) and `redact` fields for sensitive keys specific to the
   platform.
4. Use a `JsonlFileSink` (or a callback into your log pipeline) for the audit log, and a
   real `ApprovalBackend` before enabling `max_tier="high_risk"`.
5. Fill in `metadata` (owner, data location) so the instance can be inventoried.

## Minimal plain-LLM loop

```python
from mcpyse import to_anthropic_tools, handle_tool_call

tools = to_anthropic_tools(toolkit)
# ... send `tools` with the request; for each tool_use block in the reply:
content = handle_tool_call(toolkit, block.name, block.input, caller="agent-session-id")
# ... send `content` back as the tool_result
```

## Implementing an approval backend

```python
from mcpyse import ProposedAction

class TicketApprovalBackend:
    def __init__(self, psa_client):
        self.psa = psa_client

    def submit(self, action: ProposedAction) -> ProposedAction:
        self.psa.create_ticket(title=f"AI proposed: {action.tool}", description=str(action.to_dict()))
        return action

    def get(self, action_id: str):
        ...
```
