"""``mcpyse`` command line: serve a toolkit factory over MCP, or dump its tool list.

The target is ``module:attribute`` naming a :class:`~mcpyse.toolkit.Toolkit` or a
zero-argument callable returning one, e.g. ``mcpyse serve my_tools:build``.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from typing import Any, List, Optional

from mcpyse.tiers import Tier
from mcpyse.toolkit import Toolkit


def load_toolkit(target: str) -> Toolkit:
    module_name, _, attr = target.partition(":")
    if not attr:
        raise SystemExit(f"Expected module:attribute, got {target!r}")
    obj: Any = getattr(importlib.import_module(module_name), attr)
    if callable(obj) and not isinstance(obj, Toolkit):
        obj = obj()
    if not isinstance(obj, Toolkit):
        raise SystemExit(f"{target} did not produce a mcpyse.Toolkit")
    return obj


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="mcpyse")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Serve a toolkit over MCP")
    serve.add_argument("target", help="module:attribute returning a Toolkit")
    serve.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--max-tier", help="Lower the toolkit's max tier (never raises it)")

    tools = sub.add_parser("tools", help="Print the tool inventory as JSON")
    tools.add_argument("target")
    tools.add_argument("--format", choices=["generic", "anthropic", "openai", "describe"],
                       default="describe")

    args = parser.parse_args(argv)
    sys.path.insert(0, "")
    toolkit = load_toolkit(args.target)

    if args.command == "tools":
        from mcpyse import export

        fmt = {
            "generic": export.to_generic_tools,
            "anthropic": export.to_anthropic_tools,
            "openai": export.to_openai_tools,
            "describe": lambda tk: tk.describe(),
        }[args.format]
        print(json.dumps(fmt(toolkit), indent=2, default=str))
        return 0

    if args.max_tier:
        toolkit.max_tier = min(toolkit.max_tier, Tier.parse(args.max_tier))
    from mcpyse import server

    if args.transport == "http":
        server.serve_http(toolkit, host=args.host, port=args.port)
    else:
        server.serve_stdio(toolkit)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
