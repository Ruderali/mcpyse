"""Approval gating: high-risk tools return a proposed action instead of executing."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

try:  # Python 3.8+ ships Protocol in typing
    from typing import Protocol
except ImportError:  # pragma: no cover
    from typing_extensions import Protocol  # type: ignore[assignment]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ProposedAction:
    """A high-risk call that was prepared but not executed.

    Attributes:
        id: Unique id for this proposal.
        tool: Tool name.
        arguments: Arguments the agent supplied (already redacted).
        caller: Who asked (agent / session / user id), if known.
        reason: Free-text justification the agent gave, if any.
        approver: Named human who must approve, if configured.
        status: ``pending``, ``approved``, ``rejected`` or ``executed``.
        created_at: ISO-8601 UTC timestamp.
        server: Name of the server instance that prepared it.
        decided_by: Who approved or rejected it.
        decided_at: When it was approved or rejected.
    """

    tool: str
    arguments: Dict[str, Any]
    caller: Optional[str] = None
    reason: Optional[str] = None
    approver: Optional[str] = None
    server: Optional[str] = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "pending"
    created_at: str = field(default_factory=_now)
    decided_by: Optional[str] = None
    decided_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ProposedAction:
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


class ApprovalBackend(Protocol):
    """Where proposed actions go. Implement this to land approvals in a ticket system."""

    def submit(self, action: ProposedAction) -> ProposedAction:
        """Record a new proposal and return it (possibly with a backend reference)."""
        ...

    def get(self, action_id: str) -> Optional[ProposedAction]:
        """Look up a proposal by id."""
        ...


class InMemoryApprovalBackend:
    """Keeps proposals in a dict. Default backend; useful for tests and dry runs."""

    def __init__(self) -> None:
        self.actions: Dict[str, ProposedAction] = {}

    def submit(self, action: ProposedAction) -> ProposedAction:
        self.actions[action.id] = action
        return action

    def get(self, action_id: str) -> Optional[ProposedAction]:
        return self.actions.get(action_id)

    def pending(self) -> List[ProposedAction]:
        return [a for a in self.actions.values() if a.status == "pending"]

    def decide(self, action_id: str, approved: bool, by: str) -> ProposedAction:
        action = self.actions[action_id]
        action.status = "approved" if approved else "rejected"
        action.decided_by = by
        action.decided_at = _now()
        return action


class FileApprovalBackend:
    """Writes each proposal to ``<directory>/<id>.json`` for a human to review.

    Args:
        directory: Folder for proposal files. Created if missing.
    """

    def __init__(self, directory: Union[str, Path]) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, action_id: str) -> Path:
        return self.directory / f"{action_id}.json"

    def submit(self, action: ProposedAction) -> ProposedAction:
        self._path(action.id).write_text(json.dumps(action.to_dict(), indent=2), encoding="utf-8")
        return action

    def get(self, action_id: str) -> Optional[ProposedAction]:
        path = self._path(action_id)
        if not path.exists():
            return None
        return ProposedAction.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def pending(self) -> List[ProposedAction]:
        out = []
        for path in sorted(self.directory.glob("*.json")):
            action = ProposedAction.from_dict(json.loads(path.read_text(encoding="utf-8")))
            if action.status == "pending":
                out.append(action)
        return out

    def decide(self, action_id: str, approved: bool, by: str) -> ProposedAction:
        action = self.get(action_id)
        if action is None:
            raise KeyError(action_id)
        action.status = "approved" if approved else "rejected"
        action.decided_by = by
        action.decided_at = _now()
        return self.submit(action)
