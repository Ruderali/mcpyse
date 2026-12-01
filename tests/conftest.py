"""A small fake mixin-based client, shaped like the house-style API clients."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

import pytest

from mcpyse import AuditLog, MemorySink, Toolkit, tool


@dataclass
class Organization:
    id: int
    name: str
    api_key: Optional[str] = None


class OrganizationsMixin:
    def list_organizations(
        self, name: Optional[str] = None, page_size: int = 50
    ) -> List[Organization]:
        """List organizations.

        Args:
            name: Filter by exact name.
            page_size: Results per page.
        """
        orgs = list(self._orgs.values())
        if name:
            orgs = [o for o in orgs if o.name == name]
        return orgs[:page_size]

    def get_organization(self, org_id: int) -> Organization:
        """Get one organization by id.

        Args:
            org_id: Organization id.
        """
        return self._orgs[org_id]

    def update_organization(self, org_id: int, name: str) -> Organization:
        """Rename an organization."""
        self._orgs[org_id].name = name
        return self._orgs[org_id]

    def delete_organization(self, org_id: int) -> None:
        """Delete an organization and everything in it."""
        self.deleted.append(org_id)
        del self._orgs[org_id]


class PasswordsMixin:
    def get_password(self, password_id: int) -> Dict[str, object]:
        """Get a stored credential."""
        return {"id": password_id, "username": "admin", "password": "hunter2", "notes": "x"}

    @tool("read", redact=["notes"])
    def list_passwords(self) -> List[Dict[str, object]]:
        """List stored credentials."""
        return [self.get_password(1), self.get_password(2)]

    def rotate_password(self, password_id: int) -> str:
        """Rotate a credential (unknown verb: should fail closed to high risk)."""
        return "rotated"


class FakeClient(OrganizationsMixin, PasswordsMixin):
    def __init__(self) -> None:
        self._orgs = {
            1: Organization(1, "Acme", api_key="k-1"),
            2: Organization(2, "Globex"),
        }
        self.deleted: List[int] = []

    def _request(self) -> None:  # private: never a tool
        raise AssertionError

    def close(self) -> None:  # not on a mixin: never a tool
        pass


@pytest.fixture
def client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def sink() -> MemorySink:
    return MemorySink()


@pytest.fixture
def make_toolkit(client, sink):
    def make(**kw):
        kw.setdefault("audit", AuditLog(sink))
        return Toolkit(client, **kw)

    return make
