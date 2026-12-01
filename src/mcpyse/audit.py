"""Audit log: one record per tool call."""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

logger = logging.getLogger("mcpyse.audit")


@dataclass
class AuditRecord:
    """What happened on one tool call.

    ``outcome`` is ``ok``, ``error``, ``denied`` (above the server's tier) or ``proposed``
    (high-risk call turned into a proposed action).
    """

    tool: str
    tier: str
    outcome: str
    arguments: Dict[str, Any]
    caller: Optional[str] = None
    server: Optional[str] = None
    duration_ms: float = 0.0
    result_chars: int = 0
    truncated: bool = False
    error: Optional[str] = None
    proposal_id: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


AuditSink = Callable[[AuditRecord], None]


class AuditLog:
    """Fan audit records out to one or more sinks. Sink failures are logged, never raised.

    Args:
        *sinks: Callables taking an :class:`AuditRecord`.
    """

    def __init__(self, *sinks: AuditSink) -> None:
        self.sinks: List[AuditSink] = list(sinks)

    def add_sink(self, sink: AuditSink) -> None:
        self.sinks.append(sink)

    def record(self, rec: AuditRecord) -> None:
        for sink in self.sinks:
            try:
                sink(rec)
            except Exception:  # an audit sink must never break a tool call
                logger.exception("audit sink failed")


class JsonlFileSink:
    """Append each record as one JSON line to a file.

    Args:
        path: Log file path. Parent folders are created.
    """

    def __init__(self, path: Union[str, Path]) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def __call__(self, rec: AuditRecord) -> None:
        line = json.dumps(rec.to_dict(), default=str)
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


class MemorySink:
    """Keep records in a list (tests, dry runs)."""

    def __init__(self) -> None:
        self.records: List[AuditRecord] = []

    def __call__(self, rec: AuditRecord) -> None:
        self.records.append(rec)


def logging_sink(level: int = logging.INFO) -> AuditSink:
    """A sink that writes records to the ``mcpyse.audit`` logger."""

    def sink(rec: AuditRecord) -> None:
        logger.log(level, "tool call %s", json.dumps(rec.to_dict(), default=str))

    return sink
