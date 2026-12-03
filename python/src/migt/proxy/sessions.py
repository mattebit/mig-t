"""Session routing and capture storage for the proxy transport layer.

Ports the Java session model reduced to what the engine needs:

- ``SessionManager`` implements the port-per-session compatibility mode
  (migration plan §5.4): a named session owns one listener port, exactly like
  Java assigns ``op.session_port`` from ``Session.port`` and BurpExtender
  drops flows whose listener port differs. Untrusted sources (e.g. the
  ``Host`` header) are never used to infer identity; an unresolvable flow is
  recorded as unscoped and never receives an active edit.
- ``CaptureStore`` keeps the correlation records from plan §5.3 (one capture
  per flow, both snapshots, edit/drop state) instead of Burp's history.
- ``batch_passives_from_session``/``debatch_passive`` port
  ``Tools.batchPassivesFromSession``/``debatchPassive``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from migt.messages.http_message import HttpExchange


@dataclass
class Capture:
    """One correlated flow record (plan §5.3)."""

    capture_id: int
    session: str  # "" = unscoped
    listener_port: int | None = None
    exchange: HttpExchange | None = None
    edited_request: bool = False
    edited_response: bool = False
    dropped: bool = False
    matched_tests: list[str] = field(default_factory=list)
    error: str = ""


class CaptureStore:
    """Ordered per-session capture list plus an unscoped bucket."""

    def __init__(self) -> None:
        self._captures: list[Capture] = []
        self._next_id = 0

    def add(self, capture: Capture) -> Capture:
        capture.capture_id = self._next_id
        self._next_id += 1
        self._captures.append(capture)
        return capture

    def all_captures(self) -> list[Capture]:
        return list(self._captures)

    def captures_for(self, session: str) -> list[Capture]:
        """Captures routed to ``session``; unscoped captures are never returned."""
        return [c for c in self._captures if c.session == session]

    def exchanges_for(self, session: str) -> list[HttpExchange]:
        """Message list equivalent of Java ``Session.messages`` (completed flows only)."""
        return [c.exchange for c in self.captures_for(session) if c.exchange is not None]


class SessionManager:
    """Port-per-session routing (Burp ``getListenerInterface`` replacement)."""

    def __init__(self) -> None:
        self._ports: dict[str, int] = {}
        self._by_port: dict[int, str] = {}

    def register(self, name: str, port: int) -> None:
        """Bind a session name to its listener port (Java ``Session.port``)."""
        self._ports[name] = port
        self._by_port[port] = name

    def resolve_port(self, port: int | None) -> str:
        """Session name for a listener port; empty string means unscoped."""
        if port is None:
            return ""
        return self._by_port.get(int(port), "")

    @property
    def ports(self) -> dict[str, int]:
        return dict(self._ports)

    def scope(self, flow: Any) -> tuple[str, int | None]:
        """Route a flow to its session; unscoped flows get ``("", port)``."""
        from migt.proxy.adapter import listener_port

        port = listener_port(flow)
        return self.resolve_port(port), port


def batch_passives_from_session(tests: Iterable[Any]) -> dict[str, list[Any]]:
    """Java ``Tools.batchPassivesFromSession``: group tests by first session."""
    batch: dict[str, list[Any]] = {}
    for test in tests:
        if not test.sessions:
            raise ValueError(f"Undefined session in test {test.name}")
        batch.setdefault(test.sessions[0], []).append(test)
    return batch


def debatch_passive(batch: dict[str, list[Any]]) -> list[Any]:
    """Java ``Tools.debatchPassive``: flatten a session batch back to a list."""
    result: list[Any] = []
    for tests in batch.values():
        result.extend(tests)
    return result
