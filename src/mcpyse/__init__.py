"""mcpyse: turn mixin-based API clients into governed MCP / LLM tools.

Access tiers, approval gating, redaction and audit for AI tool access.
"""

from mcpyse._version import __version__
from mcpyse.approvals import (
    ApprovalBackend,
    FileApprovalBackend,
    InMemoryApprovalBackend,
    ProposedAction,
)
from mcpyse.audit import AuditLog, AuditRecord, JsonlFileSink, MemorySink, logging_sink
from mcpyse.decorators import exclude, tool
from mcpyse.exceptions import (
    ConfigurationError,
    McpyseError,
    TierError,
    ToolNotFoundError,
    ValidationError,
)
from mcpyse.export import handle_tool_call, to_anthropic_tools, to_generic_tools, to_openai_tools
from mcpyse.redaction import DEFAULT_REDACT_KEYS, NoRedaction, Redactor
from mcpyse.tiers import Tier
from mcpyse.toolkit import Toolkit, ToolResult, ToolSpec

__all__ = [
    "__version__",
    "ApprovalBackend",
    "AuditLog",
    "AuditRecord",
    "ConfigurationError",
    "DEFAULT_REDACT_KEYS",
    "FileApprovalBackend",
    "InMemoryApprovalBackend",
    "JsonlFileSink",
    "McpyseError",
    "MemorySink",
    "NoRedaction",
    "ProposedAction",
    "Redactor",
    "Tier",
    "TierError",
    "ToolNotFoundError",
    "ToolResult",
    "ToolSpec",
    "Toolkit",
    "ValidationError",
    "exclude",
    "handle_tool_call",
    "logging_sink",
    "to_anthropic_tools",
    "to_generic_tools",
    "to_openai_tools",
    "tool",
]
