"""Session-operation model (Java ``SessionOperation``).

Session operations let an active test manipulate another session's track while
it runs: ``save`` extracts parts of the track into a variable, ``insert`` adds
actions, ``mark`` places markers, ``remove`` deletes actions or marker ranges.

Java quirks preserved:

- ``getFromString`` for targets: the dotted branch contains dead cases
  (``last_url``/``all_assert`` can never match there because the branch is only
  entered when the string contains a dot) — the reachable behavior is that a
  dotted target must be one of the four element forms, anything else fails;
- ``last_open.elem.parent`` is NOT accepted (Java's dotted table has no parent
  case for it) while ``last_action.elem.parent`` and ``last_click.elem.parent``
  are;
- ``parseRange`` checks ``groupCount() != 4`` before ``find()`` — a
  non-matching string still has 4 groups, so the real rejection comes from the
  empty ``tmp`` list; both paths produce the same message;
- unknown keys raise ``Unexpected value: <key> in session operation``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

from migt.errors import MIGTRuntimeError

_RANGE_RE = re.compile(r"^(\(|\[)\s*([^\[\],]*)\s*,\s*([^\[\],]*)\s*(\)|\])$")


class SessOperationAction(Enum):
    SAVE = "save"
    INSERT = "insert"
    MARKER = "marker"
    REMOVE = "remove"


class SessOperationTarget(Enum):
    LAST_ACTION = "last_action"
    LAST_ACTION_ELEM = "last_action.elem"
    LAST_ACTION_ELEM_PARENT = "last_action.elem.parent"
    LAST_CLICK = "last_click"
    LAST_CLICK_ELEM = "last_click.elem"
    LAST_CLICK_ELEM_PARENT = "last_click.elem.parent"
    LAST_OPEN = "last_open"
    LAST_OPEN_ELEM = "last_open.elem"
    LAST_URL = "last_url"
    ALL_ASSERT = "all_assert"
    TRACK = "track"


def parse_target(s: str) -> SessOperationTarget:
    """Java ``SessOperationTarget.getFromString``.

    Java switches on the whole string; the ``parent`` flag it computes from the
    dot-split is always consistent with the matched case, so a flat table is
    equivalent. ``last_open.elem.parent`` has no case (Java default → error),
    and the ``last_url``/``all_assert`` cases inside the dotted branch are dead
    code (those strings contain no dot, so they resolve in the plain branch).
    """
    if "." in s:
        dotted = {
            "last_action.elem": SessOperationTarget.LAST_ACTION_ELEM,
            "last_action.elem.parent": SessOperationTarget.LAST_ACTION_ELEM_PARENT,
            "last_click.elem": SessOperationTarget.LAST_CLICK_ELEM,
            "last_click.elem.parent": SessOperationTarget.LAST_CLICK_ELEM_PARENT,
            "last_open.elem": SessOperationTarget.LAST_OPEN_ELEM,
        }
        try:
            return dotted[s]
        except KeyError:
            raise MIGTRuntimeError("invalid target in session operation") from None
    plain = {
        "track": SessOperationTarget.TRACK,
        "last_action": SessOperationTarget.LAST_ACTION,
        "last_click": SessOperationTarget.LAST_CLICK,
        "last_open": SessOperationTarget.LAST_OPEN,
        "last_url": SessOperationTarget.LAST_URL,
        "all_assert": SessOperationTarget.ALL_ASSERT,
    }
    try:
        return plain[s]
    except KeyError:
        raise MIGTRuntimeError("invalid target in session operation") from None


def parse_range(range_str: str) -> tuple[bool, bool, str, str]:
    """Java ``SessionOperation.parseRange`` → ``(from_incl, to_incl, at, to)``."""
    match = _RANGE_RE.match(range_str)
    # Java checks groupCount() != 4 first (always 4 for this pattern) and then
    # the collected groups; a non-match yields the same message either way
    if match is None:
        raise MIGTRuntimeError(f'invalid range in session operation: "{range_str}"')
    open_b, at, to, close_b = match.groups()
    return open_b == "[", close_b == "]", at, to


@dataclass
class SessionOperation:
    """One session-operation entry (Java ``SessionOperation`` fields)."""

    from_session: str = ""
    action: SessOperationAction | None = None
    what: str = ""
    as_: str = ""
    at: str = ""
    to: str = ""  # upper marker of the addressed range
    is_from_included: bool = False
    is_to_included: bool = False
    target: SessOperationTarget | None = None
    mark_name: str = ""


def parse_session_operation(entry: Any) -> SessionOperation:
    """Java ``SessionOperation.parseFromJson`` for one entry."""
    if not isinstance(entry, dict):
        raise MIGTRuntimeError("session operation entry must be a JSON object")
    sop = SessionOperation()
    for key in entry:
        if key == "session":
            if not isinstance(entry[key], str):
                raise MIGTRuntimeError('"session" must be a string')
            sop.from_session = entry[key]
        elif key == "save":
            if not isinstance(entry[key], str):
                raise MIGTRuntimeError('"save" must be a string')
            sop.action = SessOperationAction.SAVE
            sop.target = parse_target(entry[key])
        elif key == "as":
            if not isinstance(entry[key], str):
                raise MIGTRuntimeError('"as" must be a string')
            sop.as_ = entry[key]
        elif key == "insert":
            if not isinstance(entry[key], str):
                raise MIGTRuntimeError('"insert" must be a string')
            sop.action = SessOperationAction.INSERT
            sop.what = entry[key]
        elif key == "at":
            if not isinstance(entry[key], str):
                raise MIGTRuntimeError('"at" must be a string')
            sop.at = entry[key]
        elif key == "mark":
            if not isinstance(entry[key], str):
                raise MIGTRuntimeError('"mark" must be a string')
            sop.action = SessOperationAction.MARKER
            sop.target = parse_target(entry[key])
            # Java reads getString("name") right here; a missing "name" throws
            if "name" not in entry:
                raise MIGTRuntimeError('"mark" requires a "name" string')
            if not isinstance(entry["name"], str):
                raise MIGTRuntimeError('"name" must be a string')
            sop.mark_name = entry["name"]
        elif key == "name":
            pass  # Java: already processed together with mark
        elif key == "remove":
            if not isinstance(entry[key], str):
                raise MIGTRuntimeError('"remove" must be a string')
            sop.action = SessOperationAction.REMOVE
            if not sop.at:
                sop.at = entry[key]
        elif key == "range":
            if not isinstance(entry[key], str):
                raise MIGTRuntimeError('"range" must be a string')
            sop.is_from_included, sop.is_to_included, at, to = parse_range(entry[key])
            sop.at, sop.to = at, to
        else:
            # Java message: Unexpected value: <key> in session operation
            raise MIGTRuntimeError(f"Unexpected value: {key} in session operation")
    return sop


def parse_session_operations(op_json: dict[str, Any]) -> list[SessionOperation] | None:
    """Java ``SessionOperation.parseFromJson``: ``None`` when the key is absent."""
    if "session operations" not in op_json:
        return None
    entries = op_json["session operations"]
    if not isinstance(entries, list):
        raise MIGTRuntimeError('"session operations" must be an array')
    return [parse_session_operation(entry) for entry in entries]
