"""Parsing and validation of MIG-T test-suite JSON files.

Faithful to ``Test(JSONObject)`` + the suite wrapper handling in
``Main.readJSON``:

- Test level: unknown keys are rejected, exactly like Java.
- ``name``, ``type``, ``sessions``, ``description``, ``position`` and
  ``operations`` are effectively required (Java reads them unconditionally).
- ``result`` is optional; when present it must start with ``correct flow``,
  ``incorrect flow`` or ``assert_only`` (Java: ``ResultType.fromString``).
- Suite wrapper (``test suite``): ``filter messages`` is required when the
  wrapper is present (Java: ``getBoolean("filter messages")``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from migt.errors import ErrorCollector
from migt.language.keywords import (
    SUITE_KEYS,
    TEST_KEYS,
    TEST_REQUIRED_KEYS,
    TEST_RESULT_PREFIXES,
    TEST_TYPES,
)
from migt.language.operations import validate_operation

_RESULT_RE = re.compile(
    r"^\s*(?P<kind>" + "|".join(TEST_RESULT_PREFIXES) + r")\s*(?P<session>.*)$"
)


@dataclass
class TestModel:
    name: str
    type: str
    sessions: list[str]
    operations: list[dict[str, Any]]
    description: str = ""
    position: str = ""
    result: str = ""


@dataclass
class TestSuite:
    name: str = ""
    description: str = ""
    filter_messages: bool = True
    tests: list[TestModel] = field(default_factory=list)


def parse_test_suite(raw: str, errors: ErrorCollector, source: str = "") -> TestSuite:
    """Parse a test-suite document, collecting errors; returns the suite model."""
    suite = TestSuite()
    try:
        root = json.loads(raw)
    except json.JSONDecodeError as exc:
        errors.add(f"invalid JSON in test suite: {exc}", "", source)
        return suite

    if not isinstance(root, dict):
        errors.add("test suite root must be a JSON object", "", source)
        return suite

    for key in root:
        if key not in SUITE_KEYS:
            # Java (Main) reads only name/description/filter messages from
            # the suite root; unknown keys are silently ignored there, as
            # emitted e.g. by testplan-to-mr ("result").
            continue

    meta = root.get("test suite")
    if "test suite" in root:
        if not isinstance(meta, dict):
            errors.add('"test suite" must be a JSON object', "test suite", source)
        else:
            # Java reads only name/description/filter messages from the meta
            # object and ignores unknown keys there too.
            name = meta.get("name")
            description = meta.get("description")
            filter_messages = meta.get("filter messages")
            if not isinstance(name, str):
                errors.add('"test suite" requires a "name" string', "test suite", source)
            if not isinstance(description, str):
                errors.add('"test suite" requires a "description" string', "test suite", source)
            if not isinstance(filter_messages, bool):
                errors.add('"test suite" requires a "filter messages" boolean', "test suite", source)
            if isinstance(name, str):
                suite.name = name
            if isinstance(description, str):
                suite.description = description
            if isinstance(filter_messages, bool):
                suite.filter_messages = filter_messages

    tests = root.get("tests")
    if not isinstance(tests, list):
        errors.add('test suite must contain a "tests" array', "", source)
        return suite

    for t_index, wrapper in enumerate(tests):
        t_path = f"tests[{t_index}]"
        if not isinstance(wrapper, dict):
            errors.add("test entry must be a JSON object", t_path, source)
            continue
        # Extra keys next to "test" (e.g. a sibling "result") are silently
        # ignored, matching Java's tests[i].getJSONObject("test").
        test_json = wrapper.get("test")
        if not isinstance(test_json, dict):
            errors.add('test entry requires a "test" JSON object', t_path, source)
            continue

        test_path = f"{t_path}.test"
        _validate_test(test_json, test_path, errors, source, suite)

    return suite


def _validate_test(test: dict[str, Any], path: str, errors: ErrorCollector, source: str, suite: TestSuite) -> None:
    for key in test:
        if key not in TEST_KEYS:
            errors.add(f'invalid key "{key}" in test', path, source)

    for key in TEST_REQUIRED_KEYS:
        if key not in test:
            errors.add(f'test is missing required "{key}" key', path, source)

    for key in ("name", "description", "position"):
        value = test.get(key)
        if key in test and not isinstance(value, str):
            errors.add(f'"{key}" must be a string', path, source)

    test_type = test.get("type")
    if not isinstance(test_type, str) or test_type not in TEST_TYPES:
        errors.add(
            f'invalid type definition {test_type!r}; expected one of {sorted(TEST_TYPES)}',
            path,
            source,
        )
        test_type = ""

    sessions = test.get("sessions")
    if "sessions" in test:
        if not isinstance(sessions, list) or not sessions:
            errors.add('"sessions" must be a non-empty array of session names', path, source)
        else:
            for i, name in enumerate(sessions):
                if not isinstance(name, str) or not name:
                    errors.add(f'"sessions" entry at index {i} must be a non-empty string', path, source)

    result = test.get("result")
    if "result" in test:
        if not isinstance(result, str) or not _RESULT_RE.match(result):
            errors.add(
                f'invalid "result" {result!r}; expected "correct flow <session>", '
                f'"incorrect flow <session>" or "assert_only"',
                path,
                source,
            )

    model = TestModel(
        name=test.get("name", "") if isinstance(test.get("name"), str) else "",
        type=test_type,
        sessions=sessions if isinstance(sessions, list) else [],
        operations=[],
        description=test.get("description", "") if isinstance(test.get("description"), str) else "",
        position=test.get("position", "") if isinstance(test.get("position"), str) else "",
        result=result if isinstance(result, str) else "",
    )
    suite.tests.append(model)

    operations = test.get("operations")
    if not isinstance(operations, list):
        errors.add('"operations" must be an array', path, source)
        return
    for o_index, op in enumerate(operations):
        op_path = f"{path}.operations[{o_index}]"
        sub = ErrorCollector()
        validate_operation(op, op_path, sub, source, is_active=(test_type == "active"))
        errors.extend(sub)
        if isinstance(op, dict) and sub.ok:
            model.operations.append(op)
