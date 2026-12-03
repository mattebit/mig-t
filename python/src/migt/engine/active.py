"""Active-test execution for the engine (Java ``Operation.execute`` full path
plus ``ExecuteActives``).

Differences from the passive path, all Java-faithful:

- ``preconditions`` are evaluated first; Java assigns the overall check
  result to ``applicable`` (a failing precondition marks the operation not
  applicable);
- ``replace request``/``replace response`` swap the whole message with a
  saved variable (message-type value); the replacement only survives if no
  later module rewrites the message (Java updates ``processed_message`` from
  every module's API);
- ``at_hash_verify`` runs the stdlib At_Hash check;
- ``at_hash_update`` needs JWT re-signing (crypto extra, later phase);
- the operation result drives the flow decision: ``then: drop`` kills the
  flow, edited bytes are written back, otherwise the flow passes.

Browser/session operations (``session`` key) are out of scope until the
browser phase; they raise ``NotImplementedError`` per operation, which the
executor turns into a not-applicable outcome (Java: parsing exception →
test error).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from migt.checks.evaluator import Check
from migt.domain.variables import Var, VariableNotFoundError, get_variable_by_name
from migt.errors import MIGTRuntimeError
from migt.engine.passive import (
    OperationRuntime,
    TestOutcome,
    _run_checks,
    _run_decode_ops,
    _run_edit_ops,
    _run_message_ops,
)
from migt.engine.tracks import TrackCallbacks, TrackExecutor
from migt.language.message_types import MessageType
from migt.language.session_operations import parse_session_operations
from migt.language.track import SessionTrackAction, Track
from migt.messages.http_message import HttpExchange
from migt.operations.at_hash import AtHashCheck
from migt.operations.decode import OperationAPI
from migt.sessions.model import Session
from migt.sessions.operations import execute_session_ops


@dataclass
class ActiveOutcome:
    """Result of one active operation execution.

    The engine reports ``drop`` / edited bytes; mapping to a transport
    ``Decision`` is the coordinator's job (plan §5.5 keeps decision
    application in the transport layer).
    """

    applicable: bool = False
    result: bool = False
    error: str = ""
    drop: bool = False
    edited_request: bytes | None = None
    edited_response: bytes | None = None
    matched: list[HttpExchange] = field(default_factory=list)


def execute_active_operation(
    op_json: dict[str, Any],
    api: OperationAPI,
    runtime: OperationRuntime | None = None,
) -> ActiveOutcome:
    """Port of Java ``Operation.execute`` for active interception."""
    runtime = runtime or OperationRuntime(op_json)
    outcome = ActiveOutcome()

    action = op_json.get("action")
    if action != "intercept":
        # Java Objects.requireNonNull(getAction()) throws -> caught by the
        # proxy listener -> operation not applicable
        outcome.error = "invalid action in operation"
        return outcome

    try:
        # --- preconditions ---------------------------------------------------
        preconditions = op_json.get("preconditions", [])
        if preconditions:
            # Java: applicable = Tools.executeChecks(preconditions, ...); a
            # check failure or exception marks the operation not applicable
            try:
                for raw in preconditions:
                    check = Check(raw)
                    ok = check.execute_http(api.message, api.is_request, api.vars)
                    if not ok:
                        outcome.applicable = False
                        return outcome
                outcome.applicable = True
            except MIGTRuntimeError:
                outcome.applicable = False
                return outcome

        # --- replace request/response ----------------------------------------
        replace_request = op_json.get("replace request", "")
        replace_response = op_json.get("replace response", "")
        if api.is_request and replace_request:
            try:
                var = get_variable_by_name(replace_request, api.vars)
                outcome.edited_request = var.value if isinstance(var.value, bytes) else None
                if outcome.edited_request is None:
                    raise MIGTRuntimeError(
                        f"Variable {var.name}'s value is not a message"
                    )
                outcome.applicable = True
            except (VariableNotFoundError, KeyError, MIGTRuntimeError) as exc:
                outcome.applicable = False
                outcome.error = str(exc)
                return outcome
        elif not api.is_request and replace_response:
            try:
                var = get_variable_by_name(replace_response, api.vars)
                outcome.edited_response = var.value if isinstance(var.value, bytes) else None
                if outcome.edited_response is None:
                    raise MIGTRuntimeError(
                        f"Variable {var.name}'s value is not a message"
                    )
                outcome.applicable = True
            except (VariableNotFoundError, KeyError, MIGTRuntimeError) as exc:
                outcome.applicable = False
                outcome.error = str(exc)
                return outcome

        # --- modules (same order as the passive path) --------------------------
        runtime.applicable = True
        runtime.result = True

        _run_message_ops(op_json, api, runtime)
        if runtime.applicable and runtime.result:
            _run_edit_ops(op_json, api, runtime)
        if runtime.applicable and runtime.result:
            _run_decode_ops(op_json, api, runtime)
        if runtime.applicable and runtime.result:
            _run_checks(op_json.get("checks", []), api, runtime)
        if runtime.applicable and runtime.result:
            # --- at_hash_verify ------------------------------------------------
            if op_json.get("at_hash_verify"):
                at = AtHashCheck()
                try:
                    at.execute(api)
                except MIGTRuntimeError as exc:
                    runtime.absorb(False, False)
                    runtime.error = str(exc)
                else:
                    runtime.absorb(at.applicable, at.result)
            if op_json.get("at_hash_update"):
                raise NotImplementedError(
                    "at_hash_update requires JWT re-signing (crypto extra, later phase)"
                )
            if runtime.applicable and runtime.result and runtime.save_name:
                raw = api.message.request if api.is_request else api.message.response
                api.vars.append(Var(runtime.save_name, raw))
    except MIGTRuntimeError as exc:
        runtime.absorb(False, False)
        runtime.error = str(exc)

    outcome.applicable = runtime.applicable
    outcome.result = runtime.result
    outcome.error = outcome.error or runtime.error
    outcome.matched = [api.message]

    # --- processed message (Java processed_message) ---------------------------
    # Java updates processed_message from every module's API; a module run
    # therefore overwrites an earlier ``replace``. With no modules at all, the
    # replaced message (or nothing) stands.
    modules_ran = bool(
        op_json.get("message operations")
        or op_json.get("edit operations")
        or op_json.get("decode operations")
    )
    if outcome.applicable:
        if modules_ran:
            if api.is_request:
                outcome.edited_request = api.message.build_message(True)
            else:
                outcome.edited_response = api.message.build_message(False)

    # --- decision ---------------------------------------------------------------
    outcome.drop = op_json.get("then") == "drop"
    return outcome


# --- test-level executor (Java ExecuteActives) ---------------------------------

DEFAULT_ACTIVE_PORT = 8080  # Java: op.session_port defaults to "8080"


class SessionAction(Enum):
    """Java ``SessionOperation.SessionAction`` (the ``action`` of a session op)."""

    START = "start"
    PAUSE = "pause"
    RESUME = "resume"
    STOP = "stop"
    CLEAR_COOKIES = "clear cookies"

    @staticmethod
    def from_string(s: str | None) -> "SessionAction":
        # Java: null input -> NullPointerException
        table = {
            "start": SessionAction.START,
            "pause": SessionAction.PAUSE,
            "resume": SessionAction.RESUME,
            "stop": SessionAction.STOP,
            "clear cookies": SessionAction.CLEAR_COOKIES,
        }
        try:
            return table[s]
        except (KeyError, TypeError):
            raise MIGTRuntimeError("invalid Session action") from None


class ResultType(Enum):
    """Java ``Test.ResultType`` — the oracle of an active test."""

    CORRECT_FLOW = "correct"
    INCORRECT_FLOW = "incorrect"
    ASSERT_ONLY = "assert_only"


def parse_result(raw: str) -> tuple[ResultType | None, str]:
    """Java: ``"correct flow <session>"`` → (type, result session).

    ``assert_only`` cannot carry a session (Java checks it first). No ``result``
    key means no oracle: Java leaves ``result`` null and ``success`` untouched
    (it stays ``False``).
    """
    raw = (raw or "").strip()
    if not raw:
        return None, ""
    if "assert_only" in raw:
        return ResultType.ASSERT_ONLY, ""
    parts = raw.split("flow")
    session = parts[1].strip() if len(parts) > 1 else ""
    try:
        return {
            "correct": ResultType.CORRECT_FLOW,
            "incorrect": ResultType.INCORRECT_FLOW,
        }[parts[0].strip()], session
    except KeyError:
        # Java ResultType.fromString: "invalid result"
        raise MIGTRuntimeError("invalid result") from None


def _operation_port(
    op_json: dict[str, Any], session_ports: dict[str, int], error: list[str]
) -> int:
    """Java: from_session's port, else to_session's port, else 8080."""
    name = op_json.get("from session") or op_json.get("to session") or ""
    if not name:
        return DEFAULT_ACTIVE_PORT
    try:
        return int(session_ports[name])
    except KeyError:
        # Java getSession throws "Undefined session" -> not applicable
        error.append(f"Undefined session in operation: {name}")
        raise KeyError(name) from None


def execute_active_test(
    test_model: Any,
    msg_types: list[MessageType],
    coordinator: Any,
    session_ports: dict[str, int],
    vars: list[Var] | None = None,
    driver_factory: Any = None,
    sessions: dict[str, Session] | None = None,
    action_delay: float = 1.0,
) -> "TestOutcome":
    """Port of Java ``ExecuteActives.run``.

    Session operations (``session`` key: start/pause/resume/stop/clear
    cookies) drive one ``TrackExecutor`` per session through ``driver_factory
    (session_name, port) -> BrowserDriver``; ``driver_factory=None`` with a
    ``start`` operation is an explicit error (Java would NPE when the UI never
    created the browser — we fail the test instead, a documented deviation).

    ``sessions`` mirrors the Java ``onNewSession`` listener: pre-configured
    Session objects (with their track scripts) replace the fresh
    ``Session(name)`` ones; keys must match the test's declared names.

    Deviations from Java: a ``stop`` for a never-started session is an error
    (Java NPEs out of the whole executor thread), and track completions do not
    wake a blocked non-session operation (the coordinator's bounded timeout
    stands — plan §5.5).
    """
    vars = vars if vars is not None else []
    result_type, result_session = parse_result(getattr(test_model, "result", ""))
    outcome_errors: list[str] = []
    # Java Test fields: success = false, applicable = true, error = false
    state = {"success": False, "applicable": True, "error": ""}

    # Java: new Session(name) per test, port default "8080" (the UI's
    # onNewSession sets the real port; headless we take it from session_ports)
    sessions = sessions if sessions is not None else {
        name: Session(name, str(session_ports.get(name, DEFAULT_ACTIVE_PORT)))
        for name in getattr(test_model, "sessions", [])
    }

    executors: dict[str, TrackExecutor] = {}
    threads: dict[str, threading.Thread] = {}
    is_in_pause: dict[str, bool] = {}
    clear_cookie_asked: dict[str, bool] = {}

    def interrupt_all() -> None:
        for executor in executors.values():
            executor.request_stop()

    def get_session(name: str) -> Session:
        if name not in sessions:
            # Java getSession: ParsingException "Undefined session"
            raise MIGTRuntimeError("Undefined session")
        return sessions[name]

    def _run_session_ops(op_json: dict[str, Any]) -> None:
        """Java runs ``op.executeSessionOps`` after EVERY operation."""
        sops = parse_session_operations(op_json)
        if sops:
            vars.extend(
                v for v in execute_session_ops(sops, get_session, vars)
                if v not in vars
            )

    for op_json in test_model.operations:
        if "session" in op_json:
            try:
                session_name = op_json.get("session", "")
                action = SessionAction.from_string(op_json.get("action"))
            except MIGTRuntimeError as exc:
                # Java: Operation ctor ParsingException -> onError(test)
                state["applicable"] = False
                outcome_errors.append(str(exc))
                interrupt_all()
                break

            if action is SessionAction.START:
                try:
                    selected = get_session(session_name)
                except MIGTRuntimeError:
                    # Java: error_str set, error=true, the loop continues
                    state["error"] = "Invalid session name, maybe you didn't declare it?"
                    outcome_errors.append(state["error"])
                    _safe_session_ops(op_json, _run_session_ops, outcome_errors)
                    continue
                if driver_factory is None:
                    # Deviation: Java NPEs (session.ex never initialized)
                    state["error"] = (
                        "browser driver not available: supply driver_factory "
                        "(or install the 'browser' extra)"
                    )
                    outcome_errors.append(state["error"])
                    _safe_session_ops(op_json, _run_session_ops, outcome_errors)
                    continue
                executor, thread = _start_track(
                    session_name, selected, driver_factory, action_delay,
                    state, result_type, result_session,
                    is_in_pause, clear_cookie_asked, sessions, vars,
                )
                executors[session_name] = executor
                threads[session_name] = thread
                is_in_pause.setdefault(session_name, False)
            elif action is SessionAction.PAUSE:
                is_in_pause[session_name] = True
            elif action is SessionAction.RESUME:
                is_in_pause[session_name] = False
            elif action is SessionAction.STOP:
                # Java: executions.get(name).interrupt() — NPE (never started)
                # kills the whole executor; we flag an error instead
                if session_name in executors:
                    executors[session_name].request_stop()
                else:
                    state["error"] = "Invalid session name, maybe you didn't declare it?"
                    outcome_errors.append(state["error"])
            elif action is SessionAction.CLEAR_COOKIES:
                try:
                    get_session(session_name)
                except MIGTRuntimeError:
                    state["error"] = "Invalid session name, maybe you didn't declare it?"
                    outcome_errors.append(state["error"])
                else:
                    clear_cookie_asked[session_name] = True

            try:
                _run_session_ops(op_json)
            except MIGTRuntimeError as exc:
                # Java: ParsingException -> onError(test)
                state["applicable"] = False
                outcome_errors.append(str(exc))
                interrupt_all()
                break
            continue

        errors: list[str] = []
        try:
            port = _operation_port(op_json, session_ports, errors)
        except KeyError:
            outcome_errors.extend(errors)
            interrupt_all()
            return TestOutcome(
                name=test_model.name,
                description=test_model.description,
                passed=False,
                applicable=False,
                operation_errors=outcome_errors,
            )

        outcome = coordinator.submit(port, op_json, vars)
        if outcome.error:
            outcome_errors.append(outcome.error)
        try:
            _run_session_ops(op_json)
        except MIGTRuntimeError as exc:
            state["applicable"] = False
            outcome_errors.append(str(exc))
            interrupt_all()
            break
        if outcome.applicable:
            state["success"] = outcome.result
            state["applicable"] = True
            if not outcome.result:
                # Java: interrupt session executions and stop the test
                interrupt_all()
                break
        else:
            state["applicable"] = False
            interrupt_all()
            break

    # Java: wait for every session thread (alive_count polling)
    for thread in threads.values():
        thread.join()

    if state["error"]:
        return TestOutcome(
            name=test_model.name,
            description=test_model.description,
            passed=False,
            applicable=False,
            error=state["error"],
            operation_errors=outcome_errors,
        )
    return TestOutcome(
        name=test_model.name,
        description=test_model.description,
        passed=state["success"] if state["applicable"] else False,
        applicable=state["applicable"],
        matched_total=0,
        operation_errors=outcome_errors,
    )


def _safe_session_ops(op_json: dict[str, Any], runner: Any, errors: list[str]) -> None:
    """Java runs executeSessionOps even after a failed START; failures land in
    the surrounding catch."""
    try:
        runner(op_json)
    except MIGTRuntimeError as exc:
        errors.append(str(exc))


def _start_track(
    session_name: str,
    session: Session,
    driver_factory: Any,
    action_delay: float,
    state: dict[str, Any],
    result_type: ResultType | None,
    result_session: str,
    is_in_pause: dict[str, bool],
    clear_cookie_asked: dict[str, bool],
    sessions: dict[str, Session],
    vars: list[Var],
) -> tuple[TrackExecutor, threading.Thread]:
    """Java ExecuteActives' inline ``ExecuteTrackListener`` + thread start."""
    port = session.port

    def on_execute_done(errors: bool, current_url: str) -> None:
        if result_session in ("", session_name):
            if result_type is ResultType.CORRECT_FLOW:
                if errors or "error" in current_url:
                    state["success"] = False
            elif result_type is ResultType.INCORRECT_FLOW:
                state["success"] = errors
            # ASSERT_ONLY: no change
        # Java notifies the waiting lock here; the Python coordinator's
        # bounded timeout stands (documented deviation)

    def on_assert_done(force_result: bool) -> None:
        if result_session in ("", session_name):
            state["success"] = force_result

    def on_error() -> None:
        if result_session in ("", session_name):
            state["applicable"] = False

    callbacks = TrackCallbacks(
        on_next_session_action=_on_next_session_action(session),
        on_ask_pause=lambda: is_in_pause.get(session_name, False),
        on_ask_stop=lambda: False,  # Java returns null (unused)
        on_ask_clear_cookie=lambda: _pop_clear_cookie(clear_cookie_asked, session_name),
        on_update_track=lambda: session.track,
        on_set_var=vars.append,
        on_execute_done=on_execute_done,
        on_assert_done=on_assert_done,
        on_error=on_error,
    )
    executor = TrackExecutor(
        driver_factory(session_name, port), session.track, session_name,
        callbacks, action_delay=action_delay,
    )
    thread = threading.Thread(target=executor.run, name=session_name)
    thread.start()
    return executor, thread


def _on_next_session_action(session: Session):
    def update(
        last_action: SessionTrackAction | None,
        last_open: SessionTrackAction | None,
        last_click: SessionTrackAction | None,
        last_url: str,
    ) -> None:
        session.last_action = last_action
        session.last_open = last_open
        session.last_click = last_click
        session.last_url = last_url

    return update


def _pop_clear_cookie(flags: dict[str, bool], name: str) -> bool:
    if name in flags:
        flag = flags[name]
        flags[name] = False
        return flag
    return False
