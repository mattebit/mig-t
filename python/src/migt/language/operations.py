"""Validation of test operations (``operations[]``).

Faithful to ``Operation(JSONObject)``: active-only keys are ignored inside
passive tests, a session-action operation (``session`` + ``action`` in an
active test) ends validation immediately exactly like Java's early return —
so it requires no ``message type`` (real corpora rely on this) — and unknown
operation keys are silently ignored, like Java, which only reads the keys it
knows (the official mig SPID/CIE testplans emit op-level ``check``/``from``
keys that Java never reads). Unknown keys *inside edit operations* are still
rejected: Java's ``EditOperation`` throws ``Invalid key`` there.
"""

from __future__ import annotations

from typing import Any

from migt.errors import ErrorCollector, MIGTRuntimeError
from migt.language.checks import validate_check
from migt.language.decode_operations import validate_decode_operation
from migt.language.session_operations import parse_session_operation
from migt.language.keywords import (
    OPERATION_ACTION_VALUES,
    OPERATION_ACTIVE_KEYS,
    OPERATION_LIST_KEYS,
    OPERATION_THEN_VALUES,
)


def validate_operation(op: Any, path: str, errors: ErrorCollector, source: str = "", is_active: bool = False) -> None:
    """Validate one operation object, collecting errors."""
    if not isinstance(op, dict):
        errors.add("operation must be a JSON object", path, source)
        return

    # Java's Operation ctor only reads the keys it knows; unknown op-level
    # keys (e.g. "check"/"from" emitted by testplan-to-mr) are silently
    # ignored there, so they are here as well.

    if is_active and "session" in op:
        # Session-operation form: Java (Operation ctor) reads session + action
        # and returns immediately — "message type" and all other keys are
        # never parsed, so they are not required here either.
        if "action" not in op:
            errors.add('session operation requires an "action" string', path, source)
        elif not isinstance(op["action"], str):
            errors.add('session operation "action" must be a string', path, source)
        return

    message_type = op.get("message type")
    if not isinstance(message_type, str) or not message_type:
        errors.add('operation requires a non-empty "message type" string', path, source)

    if is_active:
        if "action" in op and (not isinstance(op["action"], str) or op["action"] not in OPERATION_ACTION_VALUES):
            errors.add(
                f'invalid operation "action" {op["action"]!r}; expected {sorted(OPERATION_ACTION_VALUES)}',
                path,
                source,
            )
        if "then" in op and (not isinstance(op["then"], str) or op["then"] not in OPERATION_THEN_VALUES):
            errors.add(
                f'invalid operation "then" {op["then"]!r}; expected {sorted(OPERATION_THEN_VALUES)}',
                path,
                source,
            )
        for key in ("from session", "to session", "save", "replace request", "replace response"):
            if key in op and not isinstance(op[key], str):
                errors.add(f'"{key}" must be a string', path, source)
        if "preconditions" in op and not isinstance(op["preconditions"], list):
            errors.add('"preconditions" must be an array of checks', path, source)
    # else: passive test — Java never reads the active-only keys, so they are
    # silently ignored here as well.

    for key in ("at_hash_verify",):
        if key in op and not isinstance(op[key], bool):
            errors.add(f'"{key}" must be a boolean', path, source)
    if "at_hash_update" in op and not isinstance(op["at_hash_update"], dict):
        errors.add('"at_hash_update" must be a JSON object', path, source)

    for key in OPERATION_LIST_KEYS:
        if key not in op:
            continue
        value = op[key]
        if not isinstance(value, list):
            errors.add(f'"{key}" must be an array', path, source)
            continue
        for index, item in enumerate(value):
            item_path = f"{path}.{key}[{index}]"
            if key in ("checks", "preconditions"):
                validate_check(item, item_path, errors, source)
            elif key == "decode operations":
                validate_decode_operation(item, item_path, errors, source)
            elif key == "message operations":
                validate_message_operation(item, item_path, errors, source)
            elif key == "edit operations":
                validate_edit_operation(item, item_path, errors, source)
            elif key == "session operations":
                validate_session_operation(item, item_path, errors, source)


def validate_session_operation(item: Any, path: str, errors: ErrorCollector, source: str = "") -> None:
    """Keys of the Java ``SessionOperation.parseFromJson`` (strict, like the
    Java parser, which throws on unknown keys)."""
    try:
        parse_session_operation(item)
    except MIGTRuntimeError as exc:
        errors.add(str(exc), path, source)


MESSAGE_OP_KEYS = {
    "from", "remove parameter", "remove match word", "edit", "edit regex",
    "in", "add", "this", "save", "save match", "as", "use", "type",
    "template", "output_path", "url decode",
}


def validate_message_operation(item: Any, path: str, errors: ErrorCollector, source: str = "") -> None:
    """Keys of the Java ``MessageOperation`` constructor (strict)."""
    if not isinstance(item, dict):
        errors.add("message operation entry must be a JSON object", path, source)
        return
    for key in item:
        if key not in MESSAGE_OP_KEYS:
            errors.add(f'Message operation key " {key}" not valid', path, source)
    if "from" in item and (not isinstance(item["from"], str) or item["from"] not in ("head", "body", "url", "raw")):
        errors.add('message operation "from" must be one of head/body/url/raw', path, source)
    if "type" in item and item["type"] not in ("http", "generate_poc"):
        errors.add("invalid message Op Type", path, source)
    if "url decode" in item and not isinstance(item["url decode"], (bool, str)):
        errors.add('"url decode" must be a boolean', path, source)
    for key in ("remove parameter", "remove match word", "edit", "edit regex",
                "add", "save", "save match"):
        if key in item and not isinstance(item[key], str):
            errors.add(f'"{key}" must be a string', path, source)


EDIT_OP_KEYS = {
    "use", "as", "value", "add tag", "add attribute", "edit tag", "edit attribute",
    "remove tag", "remove attribute", "save tag", "save attribute", "self-sign",
    "remove signature", "xml tag", "xml occurrency", "xml attribute",
    "jwt from", "jwt remove", "jwt edit", "jwt add", "jwt save", "jwt sign",
    "txt remove", "txt edit", "txt add", "txt save", "encodings", "encode",
    "from", "edit", "edit regex", "add", "remove", "key",
}


def validate_edit_operation(item: Any, path: str, errors: ErrorCollector, source: str = "") -> None:
    """Keys of the Java ``EditOperation`` constructor (strict)."""
    if not isinstance(item, dict):
        errors.add("edit operation entry must be a JSON object", path, source)
        return
    for key in item:
        if key not in EDIT_OP_KEYS:
            errors.add(f'Invalid key "{key}" in Edit Operation', path, source)
    if "from" in item and (not isinstance(item["from"], str) or item["from"] not in ("head", "body", "url", "raw")):
        errors.add('edit operation "from" must be one of head/body/url/raw', path, source)
    if "encodings" in item:
        encodings = item["encodings"]
        if not isinstance(encodings, list):
            errors.add('"encodings" must be an array', path, source)
        elif "encode" in item and not encodings:
            errors.add(
                "Using encode in Edit Operation, but not providing encodings", path, source
            )
        for i, enc in enumerate(encodings):
            if not isinstance(enc, str):
                errors.add(f'"encodings" entry at index {i} must be a string', path, source)
