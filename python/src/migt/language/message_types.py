"""Parsing and validation of ``msg_def.json`` message definitions.

Faithful to ``Tools.readMsgTypesFromJson``; unknown keys inside a message
definition are ignored (matching Java), while known keys are type-checked.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from migt.errors import ErrorCollector
from migt.language.checks import validate_check
from migt.language.keywords import MSG_DEF_KEYS


@dataclass
class MessageType:
    """A message type definition from ``msg_def.json``."""

    name: str
    is_request: bool
    checks: list[dict[str, Any]] = field(default_factory=list)
    response_name: str = ""
    request_name: str = ""
    # runtime direction flags (Java MessageType fields)
    get_by_response: bool = False
    get_by_request: bool = False
    msg_to_process_is_request: bool = False

    def __post_init__(self) -> None:
        if not self.msg_to_process_is_request:
            self.msg_to_process_is_request = self.is_request


def get_from_list(msg_types: list[MessageType], name: str) -> MessageType:
    """Java ``MessageType.getFromList``: name / response name / request name."""
    import copy

    for msg_type in msg_types:
        if msg_type.name == name:
            return msg_type
        if msg_type.response_name == name:
            clone = copy.deepcopy(msg_type)
            clone.get_by_response = True
            clone.msg_to_process_is_request = False
            return clone
        if msg_type.request_name == name:
            clone = copy.deepcopy(msg_type)
            clone.get_by_request = True
            clone.msg_to_process_is_request = True
            return clone
    raise KeyError(f'cannot find the specified message type "{name}"')


def parse_message_types(raw: str, errors: ErrorCollector, source: str = "") -> list[MessageType]:
    """Parse ``msg_def.json`` content, collecting errors; returns valid types."""
    try:
        root = json.loads(raw)
    except json.JSONDecodeError as exc:
        errors.add(f"invalid JSON in message definition file: {exc}", "", source)
        return []

    if not isinstance(root, dict):
        errors.add("message definition root must be a JSON object", "", source)
        return []

    message_types = root.get("message_types")
    if not isinstance(message_types, list):
        errors.add('message definition must contain a "message_types" array', "", source)
        return []

    parsed: list[MessageType] = []
    for index, item in enumerate(message_types):
        path = f"message_types[{index}]"
        if not isinstance(item, dict):
            errors.add("message type definition must be a JSON object", path, source)
            continue

        name = item.get("name")
        is_request = item.get("is request")

        if not isinstance(name, str) or not name:
            errors.add('message type requires a non-empty "name" string', path, source)
        if not isinstance(is_request, bool):
            errors.add('message type requires an "is request" boolean', path, source)
        if not isinstance(name, str) or not isinstance(is_request, bool):
            continue

        msg_type = MessageType(name=name, is_request=is_request)

        for key in ("response name", "request name"):
            value = item.get(key)
            if key in item and not isinstance(value, str):
                errors.add(f'"{key}" must be a string', path, source)
            elif isinstance(value, str):
                if key == "response name":
                    msg_type.response_name = value
                else:
                    msg_type.request_name = value

        checks = item.get("checks")
        if not isinstance(checks, list):
            errors.add(
                'message type definition is invalid, no checks or regex found ("checks" array required)',
                path,
                source,
            )
        else:
            for c_index, check in enumerate(checks):
                check_path = f"{path}.checks[{c_index}]"
                sub = ErrorCollector()
                validate_check(check, check_path, sub, source)
                errors.extend(sub)
                if sub.ok and isinstance(check, dict):
                    msg_type.checks.append(check)

        # Unknown msg-def keys are silently ignored (matching Java).
        parsed.append(msg_type)

    return parsed
