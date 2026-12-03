"""Validation of MIG-T check objects (``checks[]`` arrays).

Faithful to ``Check(JSONObject)`` / ``Tools.parseChecksFromJSON`` in the Java
implementation, with these documented deviations:

- Errors are collected instead of aborting at the first one.
- Unknown keys are rejected (Java does the same via the ``default:`` case).
"""

from __future__ import annotations

from typing import Any

from migt.errors import ErrorCollector
from migt.language.keywords import (
    CHECK_IN_VALUES,
    CHECK_KEYS,
    _CHECK_STRING_OR_LIST_OPS,
)

_BOOL_KEYS = ("use variable", "url decode", "is present")
_STRING_VALUE_KEYS = ("is", "is not", "matches regex", "not matches regex", "json schema compliant")
_SELECTOR_KEYS = ("check param", "check", "check regex")


def _is_java_bool(value: Any) -> bool:
    """Accept what Java's ``org.json.getBoolean`` accepts: booleans and the
    strings ``"true"``/``"false"`` (the checked-in msg_def uses string values).
    """
    if isinstance(value, bool):
        return True
    return isinstance(value, str) and value.lower() in ("true", "false")


def validate_check(check: Any, path: str, errors: ErrorCollector, source: str = "") -> None:
    """Validate one check object, appending errors to ``errors``."""
    if not isinstance(check, dict):
        errors.add("check must be a JSON object", path, source)
        return

    for key in check:
        if key not in CHECK_KEYS:
            errors.add(f'invalid key "{key}" used in check', path, source)

    if "in" not in check:
        errors.add('"in" tag cannot be empty', path, source)
    elif not isinstance(check["in"], str) or check["in"] not in CHECK_IN_VALUES:
        errors.add(
            f"invalid in \"{check['in']!r}\" for check; expected one of {sorted(CHECK_IN_VALUES)}",
            path,
            source,
        )

    # Java: a check must carry a non-empty selector (what or regex).
    selectors = [k for k in _SELECTOR_KEYS if k in check]
    if not selectors:
        errors.add("check must define one of \"check\", \"check param\" or \"check regex\"", path, source)
    else:
        for key in selectors:
            value = check[key]
            if not isinstance(value, str):
                errors.add(f'"{key}" must be a string', path, source)
            elif value == "":
                errors.add(f'"{key}" must not be empty', path, source)

    for key in _BOOL_KEYS:
        if key in check and not _is_java_bool(check[key]):
            errors.add(f'"{key}" must be a boolean', path, source)

    for key in _STRING_VALUE_KEYS:
        if key in check and not isinstance(check[key], str):
            errors.add(f'"{key}" must be a string', path, source)

    for key in _CHECK_STRING_OR_LIST_OPS:
        if key not in check:
            continue
        value = check[key]
        if isinstance(value, str):
            # Java only accepts a bare string for "is in"/"is not in"/
            # "is subset of" when "use variable" is declared on the same check.
            if key in ("is in", "is not in", "is subset of") and "use variable" not in check:
                errors.add(f'"{key}" as a string requires "use variable" to be set', path, source)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                if not isinstance(item, str):
                    errors.add(
                        f'"{key}" array values must be strings (got {type(item).__name__} at index {i})',
                        path,
                        source,
                    )
        else:
            errors.add(f'"{key}" must be a string or an array of strings', path, source)
