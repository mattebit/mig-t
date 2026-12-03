"""Active interception coordinator (the ``waiting``/``resume()`` bridge).

Java model replaced (migration plan §5.5): no global ``actual_operation``,
no unbounded Swing thread waits. A test executor thread :meth:`submit`s the
next active operation for a session and blocks on an event with a bounded
timeout; the mitmproxy hooks call :meth:`offer` for every intercepted flow —
when the flow's message type matches the pending operation, the operation's
modules run synchronously in the hook (fast, no IO) and the resulting
decision (PASS / MODIFY / DROP) plus edited bytes are handed back to the
hook for application.

Unscoped flows and unmatched messages pass through untouched, exactly like
BurpExtender only acting on ``matchMessage`` + ``INTERCEPT``.
"""

from __future__ import annotations

import threading
from typing import Any

from migt.engine.active import ActiveOutcome, execute_active_operation
from migt.errors import MIGTRuntimeError
from migt.language.message_types import MessageType, get_from_list
from migt.messages.http_message import HttpExchange
from migt.operations.decode import OperationAPI
from migt.proxy.adapter import Decision, FlowEdit, apply_decision


class _PendingOp:
    def __init__(self, op_json: dict[str, Any], vars: list[Any]):
        self.op_json = op_json
        self.vars = vars
        self.event = threading.Event()
        self.outcome: ActiveOutcome | None = None


class ActiveCoordinator:
    """One pending active operation per listener port, fulfilled by hooks.

    Java matches ``op.session_port`` (from ``from_session``/``to_session``,
    default ``8080``) against the proxy listener interface, so pending state
    is keyed by port here too.
    """

    def __init__(self, msg_types: list[MessageType], timeout: float | None = None):
        self.msg_types = msg_types
        self.timeout = timeout  # None = Java parity (wait forever)
        self._lock = threading.Lock()
        self._pending: dict[int, _PendingOp] = {}

    # --- executor side -----------------------------------------------------------

    def submit(self, port: int, op_json: dict[str, Any], vars: list[Any]) -> ActiveOutcome:
        """Block until that port produces a matching message (Java
        ``waiting.wait()``), with the optional bounded timeout."""
        pending = _PendingOp(op_json, vars)
        with self._lock:
            self._pending[port] = pending
        if not pending.event.wait(self.timeout):
            with self._lock:
                self._pending.pop(port, None)
            return ActiveOutcome(
                applicable=False, result=False,
                error=f"timeout waiting for a matching message on port {port}",
            )
        assert pending.outcome is not None
        return pending.outcome

    # --- proxy-hook side -----------------------------------------------------------

    def offer(
        self,
        exchange: HttpExchange,
        is_request: bool,
        port: int,
    ) -> ActiveOutcome | None:
        """Try to fulfill the pending operation with this message.

        Returns the outcome when the message matched and was processed
        (the hook must then apply the decision), else ``None`` (message
        passes through).
        """
        with self._lock:
            pending = self._pending.get(port)
        if pending is None:
            return None

        try:
            resolved = get_from_list(self.msg_types, pending.op_json["message type"])
        except KeyError as exc:
            # Java: getFromList exception -> applicable = false
            outcome = ActiveOutcome(applicable=False, error=str(exc))
            return self._fulfill(port, pending, outcome)

        if not exchange.matches_msg_type(resolved, resolved.msg_to_process_is_request):
            return None  # unmatched: logged by the hook, message passes

        api = OperationAPI(exchange, resolved.msg_to_process_is_request, pending.vars)
        try:
            outcome = execute_active_operation(pending.op_json, api)
        except MIGTRuntimeError as exc:
            outcome = ActiveOutcome(applicable=False, error=str(exc))
        outcome.matched.append(exchange)
        return self._fulfill(port, pending, outcome)

    def _fulfill(self, port: int, pending: _PendingOp, outcome: ActiveOutcome) -> ActiveOutcome:
        with self._lock:
            if self._pending.get(port) is pending:
                self._pending.pop(port)
        pending.outcome = outcome
        pending.event.set()
        return outcome

    # --- flow application --------------------------------------------------------

    def apply_outcome(self, flow: Any, outcome: ActiveOutcome) -> bool:
        """Write the decision onto the live flow; returns True if bytes changed."""
        if outcome.drop:
            apply_decision(flow, Decision.DROP)
            return False
        decision = (
            Decision.MODIFY
            if outcome.edited_request is not None or outcome.edited_response is not None
            else Decision.PASS
        )
        edit = FlowEdit(request=outcome.edited_request, response=outcome.edited_response)
        return apply_decision(flow, decision, edit)

    @property
    def pending_ports(self) -> list[int]:
        with self._lock:
            return list(self._pending)
