"""Passive test execution (Java ``Test.execute`` + ``Operation.execute`` ports).

Semantics preserved from Java:

- every message is evaluated against every operation while the run is still
  passing; a failing operation stops the chain for that message;
- an operation that never matches any message keeps ``applicable=False``,
  which fails the test and marks it not applicable (Java's final loop);
- ``Module`` defaults are ``result=True``/``applicable=False`` and
  ``getResult() = result and applicable``;
- per-test exceptions are reported as outcomes, not crashes (Java
  ``TestService`` catches ``Throwable`` around each test).

Improvements over Java (migration plan §10): matched messages are recorded
per operation (Java's passive path never populated them, so the API always
reported "nessun messaggio abbinato"), and per-operation/per-test errors are
structured values instead of printed stack traces.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from migt.checks.evaluator import Check
from migt.domain.variables import Var
from migt.errors import MIGTRuntimeError
from migt.language.message_types import MessageType, get_from_list
from migt.language.test_parser import TestSuite
from migt.messages.http_message import HttpExchange
from migt.operations.decode import DecodeOperation, OperationAPI
from migt.operations.edit_ops import EditOperation
from migt.operations.message_edits import MessageOperation


class OperationRuntime:
    """Runtime state of one operation (Java ``Module`` result/applicable)."""

    def __init__(self, op_json: dict[str, Any]):
        self.op_json = op_json
        self.result: bool = True
        self.applicable: bool = False
        self.matched: list[HttpExchange] = []
        self.error: str = ""
        self.save_name: str = op_json.get("save", "")

    def get_result(self) -> bool:
        # Java Module.getResult(): result & applicable
        return self.result and self.applicable

    def absorb(self, applicable: bool, result: bool) -> None:
        if not applicable:
            self.applicable = False
            self.result = False
        elif result is False:
            self.result = False


@dataclass
class TestOutcome:
    name: str
    description: str
    passed: bool | None  # None = execution error (Java "ERRORE" rows)
    applicable: bool = True
    matched_total: int = 0
    operation_errors: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def result_string(self) -> str:
        if self.passed is None:
            return f"ERRORE: {self.error}" if self.error else "ERRORE"
        base = "PASSED" if self.passed else "FAILED"
        note = " (nessun messaggio abbinato)" if self.matched_total == 0 else ""
        return base + note


def _run_checks(checks: list[Any], api: OperationAPI, runtime: OperationRuntime) -> None:
    for item in checks:
        check = item if isinstance(item, Check) else Check(item)
        try:
            ok = check.execute_http(api.message, api.is_request, api.vars)
        except MIGTRuntimeError as exc:
            # Java: ParsingException -> applicable=false, stop
            runtime.absorb(False, False)
            runtime.error = str(exc)
            return
        check.result = ok
        runtime.absorb(check.applicable, ok)
        if not (check.applicable and ok):
            return


def _run_decode_ops(op_json: dict[str, Any], api: OperationAPI, runtime: OperationRuntime) -> None:
    for decode_json in op_json.get("decode operations", []):
        dop = DecodeOperation(decode_json)
        try:
            dop.execute(api, api.vars)
        except NotImplementedError as exc:
            runtime.absorb(False, False)
            runtime.error = str(exc)
            return
        except MIGTRuntimeError as exc:
            runtime.absorb(False, False)
            runtime.error = str(exc)
            return
        runtime.absorb(dop.applicable, dop.result)
        if not (dop.applicable and dop.result):
            return
        # Java Tools.executeDecodeOps: exporter writes the decoded content back
        if isinstance(api, OperationAPI):
            dop.write_back(api)


def _run_message_ops(op_json: dict[str, Any], api: OperationAPI, runtime: OperationRuntime) -> None:
    for mop_json in op_json.get("message operations", []):
        mop = MessageOperation(mop_json)
        try:
            mop.execute(api, api.vars)
        except NotImplementedError as exc:
            runtime.absorb(False, False)
            runtime.error = str(exc)
            return
        runtime.absorb(mop.applicable, mop.result)
        if not (mop.applicable and mop.result):
            return


def _run_edit_ops(op_json: dict[str, Any], api: OperationAPI, runtime: OperationRuntime) -> None:
    for eop_json in op_json.get("edit operations", []):
        eop = EditOperation(eop_json)
        try:
            eop.execute(api, api.vars)
        except NotImplementedError as exc:
            runtime.absorb(False, False)
            runtime.error = str(exc)
            return
        except MIGTRuntimeError as exc:
            runtime.absorb(False, False)
            runtime.error = str(exc)
            return
        runtime.absorb(eop.applicable, eop.result)
        if not (eop.applicable and eop.result):
            return


def execute_operation(op_json: dict[str, Any], api: OperationAPI, runtime: OperationRuntime) -> None:
    """Port of Java ``Operation.execute`` for passive tests.

    Module order is Java's exact sequence: message operations, edit
    operations, decode operations, checks, then the ``save`` variable.
    """
    # Preconditions are an active-test feature; Java never reads them on the
    # passive path, so they are ignored here as well.

    runtime.applicable = True
    runtime.result = True

    try:
        for unsupported in ("at_hash_verify", "at_hash_update"):
            if op_json.get(unsupported):
                raise NotImplementedError(f'"{unsupported}" arrives in a later phase')

        _run_message_ops(op_json, api, runtime)
        if not (runtime.applicable and runtime.result):
            return

        _run_edit_ops(op_json, api, runtime)
        if not (runtime.applicable and runtime.result):
            return

        _run_decode_ops(op_json, api, runtime)
        if not (runtime.applicable and runtime.result):
            return

        _run_checks(op_json.get("checks", []), api, runtime)
        if not (runtime.applicable and runtime.result):
            return

        if runtime.save_name:
            raw = api.message.request if api.is_request else api.message.response
            api.vars.append(Var(runtime.save_name, raw))
    except MIGTRuntimeError as exc:
        runtime.absorb(False, False)
        runtime.error = str(exc)


def execute_test(
    test_model: Any,
    msg_types: list[MessageType],
    exchanges: list[HttpExchange],
    vars: list[Var] | None = None,
) -> TestOutcome:
    """Port of Java ``Test.execute(messageList, msgTypes)``."""
    vars = vars if vars is not None else []
    runtime_map: list[OperationRuntime] = [OperationRuntime(op) for op in test_model.operations]

    res = True
    for exchange in exchanges:
        for runtime in runtime_map:
            if not res:
                break
            try:
                resolved = get_from_list(msg_types, runtime.op_json["message type"])
            except KeyError as exc:
                return TestOutcome(
                    name=test_model.name,
                    description=test_model.description,
                    passed=None,
                    error=str(exc),
                )
            api = OperationAPI(exchange, resolved.msg_to_process_is_request, vars)
            if exchange.matches_msg_type(resolved, resolved.msg_to_process_is_request):
                runtime.matched.append(exchange)
                execute_operation(runtime.op_json, api, runtime)
                res = runtime.get_result()

    for runtime in runtime_map:
        if not runtime.applicable:
            # Java: unmatched ops fail the test and mark it not applicable
            res = False
            return TestOutcome(
                name=test_model.name,
                description=test_model.description,
                passed=res,
                applicable=False,
                matched_total=sum(len(r.matched) for r in runtime_map),
                operation_errors=[r.error for r in runtime_map if r.error],
            )

    return TestOutcome(
        name=test_model.name,
        description=test_model.description,
        passed=res,
        applicable=True,
        matched_total=sum(len(r.matched) for r in runtime_map),
        operation_errors=[r.error for r in runtime_map if r.error],
    )


def run_suite(
    suite: TestSuite,
    msg_types: list[MessageType],
    exchanges: list[HttpExchange],
) -> list[TestOutcome]:
    """Java ``TestService``-style per-test error isolation."""
    outcomes: list[TestOutcome] = []
    for test in suite.tests:
        try:
            outcomes.append(execute_test(test, msg_types, exchanges))
        except Exception as exc:  # noqa: BLE001 - Java catches Throwable per test
            outcomes.append(
                TestOutcome(
                    name=getattr(test, "name", ""),
                    description=getattr(test, "description", ""),
                    passed=None,
                    error=str(exc),
                )
            )
    return outcomes
