from __future__ import annotations

import json
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.version_info < (3, 10), reason="mcp needs Python 3.10+")


def test_mcp_round_trip(make_toolkit):
    anyio = pytest.importorskip("anyio")
    mcp = pytest.importorskip("mcp")
    if not hasattr(mcp, "Client"):
        pytest.skip("in-process client needs mcp>=2")

    from mcpyse.server import build_server

    tk = make_toolkit(max_tier="high_risk")
    server = build_server(tk)

    async def scenario():
        async with mcp.Client(server) as client:
            listed = await client.list_tools()
            assert "delete_organization" in {t.name for t in listed.tools}
            res = await client.call_tool("get_password", {"password_id": 1})
            payload = json.loads(res.content[0].text)
            assert payload["result"]["password"] == "[REDACTED]"
            res = await client.call_tool("delete_organization", {"org_id": 1})
            assert json.loads(res.content[0].text)["outcome"] == "proposed"
            res = await client.read_resource("mcpyse://server/metadata")
            assert json.loads(res.contents[0].text)["max_tier"] == "high_risk"

    anyio.run(scenario)
