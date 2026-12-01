"""Plain LLM tool definitions for agents that don't speak MCP."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from mcpyse.toolkit import Toolkit


def to_generic_tools(toolkit: Toolkit) -> List[Dict[str, Any]]:
    """``[{"name", "description", "input_schema", "tier"}]`` for every visible tool."""
    return [
        {
            "name": t.name,
            "description": t.public_description(),
            "input_schema": t.public_schema(),
            "tier": t.tier.label,
        }
        for t in toolkit.tools()
    ]


def to_anthropic_tools(toolkit: Toolkit) -> List[Dict[str, Any]]:
    """Tool definitions in the Anthropic Messages API ``tools`` format."""
    return [
        {"name": t.name, "description": t.public_description(), "input_schema": t.public_schema()}
        for t in toolkit.tools()
    ]


def to_openai_tools(toolkit: Toolkit) -> List[Dict[str, Any]]:
    """Tool definitions in the OpenAI-style ``{"type": "function", ...}`` format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.public_description(),
                "parameters": t.public_schema(),
            },
        }
        for t in toolkit.tools()
    ]


def handle_tool_call(
    toolkit: Toolkit,
    name: str,
    arguments: Any,
    *,
    caller: Optional[str] = None,
) -> str:
    """Run one tool call from an LLM response and return a JSON string for the tool result.

    ``arguments`` may be a dict or a JSON string (as OpenAI-style APIs return it).
    """
    if isinstance(arguments, str):
        arguments = json.loads(arguments or "{}")
    result = toolkit.call(name, arguments or {}, caller=caller)
    return json.dumps(result.to_dict(), default=str)
