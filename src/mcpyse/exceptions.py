"""Exception tree for mcpyse."""

from __future__ import annotations


class McpyseError(Exception):
    """Base class for every mcpyse error."""


class ToolNotFoundError(McpyseError):
    """Raised when a tool name is not registered (or is above the server's max tier)."""


class TierError(McpyseError):
    """Raised when a tool's tier is above what the server instance allows."""


class ValidationError(McpyseError):
    """Raised when tool arguments do not match the tool's signature."""


class ConfigurationError(McpyseError):
    """Raised for an invalid registry or server configuration."""
