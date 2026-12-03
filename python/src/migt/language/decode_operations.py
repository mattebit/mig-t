"""Validation of decode operations (``decode operations[]`` arrays).

Faithful to ``DecodeOperation(JSONObject)``:

- unknown keys are silently ignored (Java's key switch has a no-op
  ``default``; real corpora rely on this with keys such as ``jwt from``);
- the Java constructor's ``jwe encrypt`` case is missing a ``break`` and
  always falls through to ``default``, so that key always raises a
  ``ParsingException`` in Java. We accept the key here (documented
  deviation; fix tracked in the migration plan §10.12).
"""

from __future__ import annotations

from typing import Any

from migt.errors import ErrorCollector
from migt.language.checks import validate_check
from migt.language.keywords import (
    DECODE_ENCODING_VALUES,
    DECODE_FROM_VALUES,
    DECODE_KEYS,
    DECODE_TYPE_VALUES,
)


def validate_decode_operation(op: Any, path: str, errors: ErrorCollector, source: str = "") -> None:
    """Validate one decode operation (recursively), collecting errors."""
    if not isinstance(op, dict):
        errors.add("decode operation must be a JSON object", path, source)
        return

    for key in op:
        if key not in DECODE_KEYS:
            # Java silently ignores unknown keys here (no-op `default` in the
            # DecodeOperation key switch), so we do too — real corpora
            # (e.g. the mig SPID/CIE testplans) carry keys such as
            # "jwt from" inside decode operations.
            continue

    if "type" in op and (not isinstance(op["type"], str) or op["type"] not in DECODE_TYPE_VALUES):
        errors.add(
            f'invalid decode operation "type" {op["type"]!r}; expected one of {sorted(DECODE_TYPE_VALUES)}',
            path,
            source,
        )

    for key in ("decode param", "decode regex"):
        if key in op and not isinstance(op[key], str):
            errors.add(f'"{key}" must be a string', path, source)
    if "decode param" in op and "decode regex" in op:
        errors.add('only one of "decode param" / "decode regex" may be set', path, source)

    if "from" in op and (not isinstance(op["from"], str) or op["from"] not in DECODE_FROM_VALUES):
        errors.add(
            f'invalid decode operation "from" {op["from"]!r}; expected one of {sorted(DECODE_FROM_VALUES)}',
            path,
            source,
        )

    if "encodings" in op:
        encodings = op["encodings"]
        if not isinstance(encodings, list):
            errors.add('"encodings" must be an array of strings', path, source)
        else:
            for i, encoding in enumerate(encodings):
                if not isinstance(encoding, str) or encoding not in DECODE_ENCODING_VALUES:
                    errors.add(
                        f'invalid encoding {encoding!r} at index {i}; expected one of {sorted(DECODE_ENCODING_VALUES)}',
                        path,
                        source,
                    )

    for key in ("jwt check sig", "jwe decrypt", "jwe encrypt"):
        if key in op and not isinstance(op[key], str):
            errors.add(f'"{key}" must be a string containing a PEM key', path, source)

    for key in ("checks", "edits", "decode operations"):
        if key not in op:
            continue
        value = op[key]
        if not isinstance(value, list):
            errors.add(f'"{key}" must be an array', path, source)
            continue
        for index, item in enumerate(value):
            item_path = f"{path}.{key}[{index}]"
            if key == "checks":
                validate_check(item, item_path, errors, source)
            elif key == "decode operations":
                validate_decode_operation(item, item_path, errors, source)
            else:  # "edits"
                from migt.language.operations import validate_edit_operation

                validate_edit_operation(item, item_path, errors, source)
