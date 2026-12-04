from __future__ import annotations

import json
from typing import Dict, List

import pytest

from mcpyse import (
    ConfigurationError,
    FileApprovalBackend,
    InMemoryApprovalBackend,
    Tier,
    Toolkit,
    handle_tool_call,
    to_anthropic_tools,
    to_openai_tools,
)
from mcpyse.schema import build_input_schema
from mcpyse.tiers import infer_tier

# ---------------------------------------------------------------- tiering


def test_discovery_and_inferred_tiers(make_toolkit):
    tk = make_toolkit(max_tier="high_risk")
    tiers = {t.name: t.tier for t in tk.all_tools()}
    assert tiers == {
        "list_organizations": Tier.READ,
        "get_organization": Tier.READ,
        "update_organization": Tier.WRITE,
        "delete_organization": Tier.HIGH_RISK,
        "get_password": Tier.READ,
        "list_passwords": Tier.READ,
        "rotate_password": Tier.HIGH_RISK,  # unknown verb fails closed
    }


def test_max_tier_filters_listing(make_toolkit):
    assert {t.name for t in make_toolkit(max_tier="read").tools()} == {
        "list_organizations",
        "get_organization",
        "get_password",
        "list_passwords",
    }
    assert "update_organization" in {t.name for t in make_toolkit(max_tier="write").tools()}
    assert "delete_organization" not in {t.name for t in make_toolkit(max_tier="write").tools()}


def test_above_tier_call_is_denied_and_audited(make_toolkit, client, sink):
    tk = make_toolkit(max_tier="read")
    res = tk.call("update_organization", {"org_id": 1, "name": "X"}, caller="agent-1")
    assert res.outcome == "denied"
    assert client._orgs[1].name == "Acme"
    assert sink.records[-1].outcome == "denied"
    assert sink.records[-1].caller == "agent-1"


def test_unknown_tool_denied(make_toolkit):
    assert make_toolkit().call("nope").outcome == "denied"


def test_config_overrides_and_exclusion(make_toolkit):
    tk = make_toolkit(
        max_tier="write",
        config={
            "rotate_password": "write",
            "PasswordsMixin.get_password": False,
            "list_organizations": {"name": "find_orgs"},
        },
        prefix="fake_",
    )
    names = {t.name: t.tier for t in tk.all_tools()}
    assert names["fake_rotate_password"] is Tier.WRITE
    assert "fake_get_password" not in names
    assert "fake_find_orgs" in names


def test_star_false_only_registers_named_or_decorated(make_toolkit):
    tk = make_toolkit(config={"*": False, "get_organization": "read"})
    assert {t.name for t in tk.all_tools()} == {"get_organization", "list_passwords"}


def test_bad_config_raises(make_toolkit):
    with pytest.raises(ConfigurationError):
        make_toolkit(config={"get_organization": {"colour": "red"}})


def test_infer_tier():
    assert infer_tier("list_things") is Tier.READ
    assert infer_tier("create_thing") is Tier.WRITE
    assert infer_tier("isolate_device") is Tier.HIGH_RISK
    assert Tier.parse("high-risk") is Tier.HIGH_RISK


# ---------------------------------------------------------------- calling


def test_read_call_returns_jsonable_models(make_toolkit, sink):
    res = make_toolkit().call("get_organization", {"org_id": 2})
    assert res.outcome == "ok"
    assert res.content == {"id": 2, "name": "Globex", "api_key": "[REDACTED]"}
    rec = sink.records[-1]
    assert rec.outcome == "ok" and rec.tier == "read" and rec.result_chars > 0


def test_write_call_executes(make_toolkit, client):
    res = make_toolkit(max_tier="write").call("update_organization", {"org_id": 1, "name": "New"})
    assert res.outcome == "ok"
    assert client._orgs[1].name == "New"


def test_bad_arguments_are_errors_not_exceptions(make_toolkit):
    tk = make_toolkit()
    assert tk.call("get_organization", {}).outcome == "error"
    assert tk.call("get_organization", {"org_id": 1, "extra": 1}).outcome == "error"
    assert tk.call("get_organization", {"org_id": 999}).outcome == "error"  # KeyError


# ---------------------------------------------------------------- gating


def test_high_risk_is_prepare_only(make_toolkit, client, sink):
    backend = InMemoryApprovalBackend()
    tk = make_toolkit(max_tier="high_risk", approvals=backend, approver="ops-lead")
    res = tk.call(
        "delete_organization", {"org_id": 1, "reason": "duplicate record"}, caller="agent"
    )
    assert res.outcome == "proposed"
    assert client.deleted == [] and 1 in client._orgs  # never executed
    proposal = backend.pending()[0]
    assert proposal.tool == "delete_organization"
    assert proposal.arguments == {"org_id": 1}
    assert proposal.reason == "duplicate record"
    assert proposal.approver == "ops-lead"
    assert sink.records[-1].outcome == "proposed"
    assert sink.records[-1].proposal_id == proposal.id
    assert res.to_dict()["proposed_action"]["id"] == proposal.id


def test_high_risk_schema_has_reason_and_label(make_toolkit):
    tk = make_toolkit(max_tier="high_risk")
    spec = tk.get("delete_organization")
    assert "reason" in spec.public_schema()["properties"]
    assert spec.public_description().startswith("[PREPARE-ONLY")


def test_file_approval_backend(make_toolkit, tmp_path):
    backend = FileApprovalBackend(tmp_path / "approvals")
    tk = make_toolkit(max_tier="high_risk", approvals=backend)
    res = tk.call("delete_organization", {"org_id": 2})
    assert backend.get(res.proposal.id).status == "pending"
    backend.decide(res.proposal.id, approved=True, by="alice")
    assert backend.get(res.proposal.id).status == "approved"
    assert backend.pending() == []


# ---------------------------------------------------------------- redaction


def test_default_redaction_in_results(make_toolkit):
    res = make_toolkit().call("get_password", {"password_id": 1})
    assert res.content["password"] == "[REDACTED]"
    assert res.content["username"] == "admin"
    org = make_toolkit().call("get_organization", {"org_id": 1}).content
    assert org["api_key"] == "[REDACTED]"


def test_per_tool_redaction(make_toolkit):
    items = make_toolkit().call("list_passwords").content
    assert all(i["notes"] == "[REDACTED]" and i["password"] == "[REDACTED]" for i in items)


def test_arguments_redacted_in_audit(make_toolkit, sink):
    tk = make_toolkit()
    tk.add_function(lambda token, q: q, "read", name="echo")
    tk.call("echo", {"token": "s3cret", "q": "hi"})
    assert sink.records[-1].arguments == {"token": "[REDACTED]", "q": "hi"}


def test_secret_string_never_serialised(make_toolkit):
    class SecretString:
        def get_secret_value(self):
            return "boom"

    tk = make_toolkit()
    tk.add_function(lambda: {"cred": SecretString()}, "read", name="leak")
    assert "boom" not in json.dumps(tk.call("leak").content)


def test_result_cap(make_toolkit, sink):
    tk = make_toolkit(max_result_chars=60)
    res = tk.call("list_organizations")
    assert res.truncated
    assert res.content["truncated"] is True
    assert res.content["returned"] < res.content["total_items"]
    assert sink.records[-1].truncated


# ---------------------------------------------------------------- schema / export


def test_schema_from_hints_and_docstring(client):
    schema = build_input_schema(client.list_organizations)
    assert schema["properties"]["name"] == {
        "type": "string",
        "description": "Filter by exact name.",
    }
    assert schema["properties"]["page_size"]["default"] == 50
    assert "required" not in schema
    assert build_input_schema(client.get_organization)["required"] == ["org_id"]


def test_exports(make_toolkit):
    tk = make_toolkit()
    assert {t["name"] for t in to_anthropic_tools(tk)} == {t.name for t in tk.tools()}
    assert to_openai_tools(tk)[0]["type"] == "function"
    out = json.loads(handle_tool_call(tk, "get_organization", '{"org_id": 2}'))
    assert out["result"]["name"] == "Globex"


def test_describe_metadata(make_toolkit):
    tk = make_toolkit(metadata={"owner": "service-desk", "data_location": "vendor cloud"})
    d = tk.describe()
    assert d["metadata"]["owner"] == "service-desk"
    assert d["max_tier"] == "read"


class _PlainClient:
    """No mixins: public methods should be discovered as a fallback."""

    def __init__(self) -> None:
        self.deleted: List[int] = []

    def list_widgets(self, limit: int = 10) -> List[Dict[str, object]]:
        """List widgets."""
        return [{"id": 1, "token": "abc"}][:limit]

    def update_widget(self, widget_id: int, name: str) -> Dict[str, object]:
        """Rename a widget."""
        return {"id": widget_id, "name": name}

    def delete_widget(self, widget_id: int) -> None:
        """Delete a widget."""
        self.deleted.append(widget_id)

    def _private(self) -> None:  # never exposed
        pass


def test_plain_client_fallback_discovery():
    tk = Toolkit(max_tier="high_risk")
    tk.add_client(_PlainClient(), prefix="w_")
    tiers = {t.name: t.tier.label for t in tk.tools()}
    assert tiers == {
        "w_list_widgets": "read",
        "w_update_widget": "write",
        "w_delete_widget": "high_risk",
    }
    assert tk.get("w_list_widgets").source == "_PlainClient.list_widgets"


def test_plain_client_fallback_respects_rules():
    client = _PlainClient()
    tk = Toolkit(max_tier="high_risk")
    tk.add_client(
        client,
        exclude=["update_widget"],
        config={"delete_widget": "write"},
    )
    names = {t.name: t.tier.label for t in tk.tools()}
    assert names == {"list_widgets": "read", "delete_widget": "write"}
    assert tk.call("list_widgets").content[0]["token"] == "[REDACTED]"
    assert tk.call("delete_widget", {"widget_id": 3}).ok
    assert client.deleted == [3]

    only = Toolkit()
    only.add_client(_PlainClient(), include=["list_widgets"])
    assert [t.name for t in only.tools()] == ["list_widgets"]


def test_mixin_clients_do_not_use_fallback(client):
    tk = Toolkit(client, max_tier="high_risk")
    assert all(t.source.split(".")[0].endswith("Mixin") for t in tk.tools())
