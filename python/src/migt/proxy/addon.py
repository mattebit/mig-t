"""The mitmproxy addon (transport-only replacement of ``BurpExtender``).

Loaded with ``mitmdump -s`` (or ``mitmproxy --scripts``) once the optional
``proxy`` extra is installed. Like Java's ``BurpExtender.processProxyMessage``
it reacts to every intercepted message, but the split is different: mitmproxy
gives the ``request(flow)`` hook before the request is forwarded and the
``response(flow)`` hook when the pair is complete. This addon:

- scopes each flow to a session through its listener port
  (port-per-session compatibility mode; unscoped flows are recorded but never
  touched, plan §5.4);
- keeps a ``CaptureStore`` of complete exchanges (plan §5.3 correlation
  records — one record per flow, not per hook);
- when ``migt_passive`` is enabled, executes the loaded passive suites against
  the session's completed exchanges whenever a response is observed
  (Java equivalent: ``ExecutePassives`` running ``Test.execute`` over
  ``session.messages`` after a track finishes);
- applies engine decisions to live flows through
  ``migt.proxy.adapter.apply_decision`` — used by the later active-test phase.

No check or test-language semantics live here: suite/operation execution is
delegated to ``migt.engine.passive.run_suite``.

The module imports nothing from mitmproxy, so the whole engine remains usable
without the proxy dependency; mitmdump injects the real objects at runtime.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from migt.engine.passive import TestOutcome, run_suite
from migt.errors import ErrorCollector
from migt.language.message_types import MessageType, parse_message_types
from migt.language.test_parser import TestSuite, parse_test_suite
from migt.messages.http_message import HttpExchange
from migt.proxy.adapter import Decision, FlowEdit, apply_decision, flow_to_exchange
from migt.proxy.coordinator import ActiveCoordinator
from migt.proxy.sessions import (
    Capture,
    CaptureStore,
    SessionManager,
    batch_passives_from_session,
)

log = logging.getLogger("migt")

_OPTIONS = ("migt_msg_def", "migt_suites", "migt_session_ports", "migt_passive", "migt_active_timeout")


def _load_msg_defs(paths: list[str]) -> tuple[list[MessageType], ErrorCollector]:
    errors = ErrorCollector()
    msg_types: list[MessageType] = []
    for path in paths:
        if not Path(path).is_file():
            errors.add("file not found", source=str(path))
            continue
        msg_types.extend(parse_message_types(
            Path(path).read_text(encoding="utf-8"), errors, source=str(path),
        ))
    return msg_types, errors


def _load_suites(paths: list[str]) -> tuple[list[tuple[str, TestSuite]], ErrorCollector]:
    """Load suites; returns (path, suite) pairs — invalid suites are skipped."""
    loaded: list[tuple[str, TestSuite]] = []
    errors = ErrorCollector()
    for path in paths:
        if not Path(path).is_file():
            errors.add("file not found", source=str(path))
            continue
        suite_errors = ErrorCollector()
        suite = parse_test_suite(
            Path(path).read_text(encoding="utf-8"), suite_errors, source=str(path),
        )
        if not suite_errors.ok:
            errors.extend(suite_errors, prefix="")
            continue
        loaded.append((path, suite))
    return loaded, errors


class MIGTAddon:
    """mitmproxy addon wiring captured flows into the MIG-T engine."""

    def __init__(self) -> None:
        self.sessions = SessionManager()
        self.store = CaptureStore()
        self.msg_types: list[MessageType] = []
        self.suites: list[tuple[str, TestSuite]] = []
        self.passive_enabled = True
        self.setup_errors = ErrorCollector()
        # Latest outcomes per (suite path, session); replaced on each re-run.
        self.outcomes: dict[tuple[str, str], list[TestOutcome]] = {}
        # Active interception bridge; enabled with enable_active().
        self.active_coordinator: ActiveCoordinator | None = None
        self._active_timeout: float = 0.0

    # --- mitmproxy lifecycle -------------------------------------------------

    def load(self, loader: Any) -> None:
        """Register options (mitmproxy calls this once the addon is added)."""
        loader.add_option(
            "migt_msg_def", "sequence of str", [],
            "MIG-T msg_def.json files (repeatable)",
        )
        loader.add_option(
            "migt_suites", "sequence of str", [],
            "MIG-T test-suite files to execute passively (repeatable)",
        )
        loader.add_option(
            "migt_session_ports", "str", "{}",
            'JSON mapping of session name to listener port, e.g. {"s1": 8081}',
        )
        loader.add_option(
            "migt_passive", "bool", True,
            "Execute passive suites against completed exchanges",
        )
        loader.add_option(
            "migt_active_timeout", "float", 0.0,
            "Seconds an active operation waits for a matching message "
            "(0 = wait forever, Java parity)",
        )

    def configure(self, updated: set[str]) -> None:
        """Re-read MIG-T options (mitmproxy calls this on option changes)."""
        if not any(name in updated for name in _OPTIONS):
            return
        options = self._read_options()
        self.setup_errors = ErrorCollector()
        self.msg_types, errors = _load_msg_defs(options["migt_msg_def"])
        if not errors.ok:
            self.setup_errors.extend(errors, prefix="")
        self.sessions = SessionManager()
        self.store = CaptureStore()
        self.outcomes = {}
        self.active_coordinator = None  # rebuilt by enable_active()
        try:
            ports = json.loads(options["migt_session_ports"] or "{}")
            for name, port in ports.items():
                self.sessions.register(name, int(port))
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self.setup_errors.add(f"invalid migt_session_ports: {exc}", source="options")
        self.passive_enabled = bool(options["migt_passive"])
        timeout = float(options.get("migt_active_timeout", 0.0) or 0.0)
        self._active_timeout = timeout
        if self.active_coordinator is not None:
            self.active_coordinator.timeout = timeout or None
        self.reload_suites()
        log.info("MIG-T addon configured: sessions=%s", self.sessions.ports)

    def _read_options(self) -> dict[str, Any]:
        """Option values: mitmproxy's ``ctx.options`` when running inside it,
        otherwise the plain values set by :meth:`apply_options` (tests)."""
        try:  # lazy import: only available when running under mitmproxy
            from mitmproxy import ctx  # type: ignore[import-not-found]

            return {
                "migt_msg_def": list(ctx.options.migt_msg_def),
                "migt_suites": list(ctx.options.migt_suites),
                "migt_session_ports": ctx.options.migt_session_ports,
                "migt_passive": bool(ctx.options.migt_passive),
            }
        except ImportError:
            return {
                "migt_msg_def": list(getattr(self, "_opt_msg_def", [])),
                "migt_suites": list(getattr(self, "_opt_suites", [])),
                "migt_session_ports": getattr(self, "_opt_session_ports", "{}"),
                "migt_passive": getattr(self, "_opt_passive", True),
            }

    def apply_options(
        self,
        msg_def: list[str] | None = None,
        suites: list[str] | None = None,
        session_ports: str = "{}",
        passive: bool = True,
    ) -> None:
        """Configure from plain values (also used by tests without mitmproxy)."""
        self._opt_msg_def = list(msg_def or [])
        self._opt_suites = list(suites or [])
        self._opt_session_ports = session_ports
        self._opt_passive = passive
        self.configure(set(_OPTIONS))

    def reload_suites(self) -> None:
        self.suites, errors = _load_suites(self._read_options()["migt_suites"])
        if not errors.ok:
            self.setup_errors.extend(errors, prefix="")

    def enable_active(self, timeout: float | None = None) -> ActiveCoordinator:
        """Activate active-test interception over the loaded message types."""
        from migt.proxy.coordinator import ActiveCoordinator

        self.active_coordinator = ActiveCoordinator(
            self.msg_types, timeout=timeout if timeout else self._active_timeout or None,
        )
        return self.active_coordinator

    # --- flow hooks -----------------------------------------------------------

    def _handle_active(self, flow: Any, session: str, port: int | None, is_request: bool) -> None:
        """Interception path (Java processProxyMessage + processMatchedMsg)."""
        if self.active_coordinator is None or session == "" or port is None:
            return
        exchange = flow_to_exchange(flow)
        outcome = self.active_coordinator.offer(exchange, is_request, port)
        if outcome is None:
            return  # unmatched message passes through untouched
        changed = self.active_coordinator.apply_outcome(flow, outcome)
        log.info(
            "active op on session %s: applicable=%s result=%s decision=%s changed=%s",
            session, outcome.applicable, outcome.result, outcome.drop and "DROP" or "apply", changed,
        )

    def request(self, flow: Any) -> None:
        """Before forwarding: intercept if active, then scope and capture."""
        session, port = self.sessions.scope(flow)
        self._handle_active(flow, session, port, is_request=True)
        capture = self.store.add(
            Capture(capture_id=0, session=session, listener_port=port)
        )
        capture.exchange = flow_to_exchange(flow, session=session, capture_id=capture.capture_id)
        if not session:
            log.debug("flow %d unscoped (port %s)", capture.capture_id, port)

    def response(self, flow: Any) -> None:
        """Pair complete: intercept if active, refresh capture, run passives."""
        session, port = self.sessions.scope(flow)
        self._handle_active(flow, session, port, is_request=False)
        capture = self._capture_for_flow(flow)
        exchange = flow_to_exchange(flow)
        if capture is None:
            # response arrived without a request hook (e.g. addon added mid-run)
            capture = self.store.add(
                Capture(capture_id=0, session=session, listener_port=port)
            )
            capture.exchange = exchange
        else:
            # keep the request snapshot from the request event, add the response
            request_only = capture.exchange.request
            exchange.request = request_only
            exchange = HttpExchange.from_raw(
                request=request_only,
                response=exchange.response,
                index=capture.capture_id,
                host=exchange.host, port=exchange.port,
                protocol=exchange.protocol, request_url=exchange.request_url,
            )
            capture.exchange = exchange
        if self.passive_enabled:
            return self.run_passives(capture.session)
        return []

    def _capture_for_flow(self, flow: Any) -> Capture | None:
        """Most recent capture whose stored request matches this flow's."""
        request_bytes = flow_to_exchange(flow).request
        for capture in reversed(self.store.all_captures()):
            if capture.exchange is not None and capture.exchange.request == request_bytes:
                return capture
        return None

    # --- passive execution -----------------------------------------------------

    def run_passives(self, session: str) -> list[TestOutcome]:
        """Execute this session's passive tests (Java ``ExecutePassives`` batch).

        Java batches tests by their first declared session, refuses tests with
        an undefined session, and runs ``Test.execute(session.messages,
        msgTypes)``. Improvements over Java: results are structured
        ``TestOutcome`` values and per-suite failures are isolated.
        """
        if session == "" or not self.suites:
            return []
        self.reload_suites()
        exchanges: list[HttpExchange] = self.store.exchanges_for(session)
        results: list[TestOutcome] = []
        for path, suite in self.suites:
            try:
                batch = batch_passives_from_session([
                    test for test in suite.tests if test.type == "passive"
                ])
            except ValueError as exc:
                log.error("%s: %s", path, exc)
                self.setup_errors.add(str(exc), source=path)
                continue
            tests = batch.get(session)
            if not tests:
                continue
            outcomes = run_suite(
                type("Suite", (), {"tests": tests, "name": suite.name,
                                   "description": suite.description,
                                   "filter_messages": suite.filter_messages})(),
                self.msg_types, exchanges,
            )
            self.outcomes[(path, session)] = outcomes
            results.extend(outcomes)
            for outcome in outcomes:
                log.info("[%s/%s] %s: %s", session, Path(path).name,
                         outcome.name, outcome.result_string)
        return results

    # --- decision application (active phase plumbing) ---------------------------

    def apply_to_flow(self, flow: Any, decision: Decision, edit: FlowEdit | None = None) -> bool:
        """Apply an engine decision to a live flow (plan §5.5)."""
        return apply_decision(flow, decision, edit)


# mitmdump entry point: mitmproxy picks up this list when the file is loaded
# with ``mitmdump -s``. Creating the addon imports nothing from mitmproxy.
addons: list[Any] = [MIGTAddon()]
