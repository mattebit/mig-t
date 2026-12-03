"""Execution of session operations (Java ``Operation.executeSessionOps``).

Runs the ``session operations`` of one active operation against the test's
sessions: ``save`` extracts values into variables, ``insert`` rewrites tracks,
``mark`` places markers, ``remove`` deletes track actions.
"""

from __future__ import annotations

from typing import Any, Callable

from migt.domain.variables import Var, build_string_with_vars
from migt.errors import MIGTRuntimeError
from migt.language.session_operations import (
    SessOperationAction,
    SessOperationTarget,
    SessionOperation,
)
from migt.sessions.model import Session


def find_parent_div(elem: str) -> str:
    """Java ``Tools.findParentDiv``: truncate an xpath at the last ``div``
    segment before the leaf (index syntax stripped from the kept segment).

    Java quirks: input must be ``type=xpath`` (exactly one ``=``); the scan
    starts at the second-to-last segment and never looks at segment 0; with no
    div found the input is returned unchanged.
    """
    split1 = elem.split("=")
    if len(split1) != 2:
        raise MIGTRuntimeError(
            f'invalid input "{elem}" for finding parent div'
        )
    split = split1[1].split("/")
    if len(split) == 0:
        return elem
    cut_indx = -1
    for i in range(len(split) - 2, 0, -1):
        if "div" in split[i]:
            cut_indx = i
            break
    if cut_indx == -1:
        return elem
    res = split1[0] + "="
    for i in range(1, cut_indx + 1):
        if i == cut_indx:
            # remove the [n] index from the kept div segment
            res += "/" + split[i].split("[", 1)[0]
        else:
            res += "/" + split[i]
    return res


def _save_value(
    sop: SessionOperation, session: Session
) -> str:
    """Resolve a SAVE target to its string value (Java's target switch)."""
    assert sop.target is not None
    target = sop.target
    if target is SessOperationTarget.TRACK:
        # caller handles the marker range (needs the session's track)
        raise AssertionError("TRACK handled by caller")
    if target is SessOperationTarget.LAST_ACTION:
        if session.last_action is None:
            raise MIGTRuntimeError("NullPointerException")  # Java NPE parity
        return session.last_action.to_string()
    if target is SessOperationTarget.LAST_ACTION_ELEM:
        if session.last_action is None:
            raise MIGTRuntimeError("NullPointerException")
        return session.last_action.elem
    if target is SessOperationTarget.LAST_ACTION_ELEM_PARENT:
        if session.last_action is None:
            raise MIGTRuntimeError("NullPointerException")
        return find_parent_div(session.last_action.elem)
    if target is SessOperationTarget.LAST_CLICK:
        if session.last_click is None:
            raise MIGTRuntimeError("NullPointerException")
        return session.last_click.to_string()
    if target is SessOperationTarget.LAST_CLICK_ELEM:
        if session.last_click is None:
            raise MIGTRuntimeError("NullPointerException")
        return session.last_click.elem
    if target is SessOperationTarget.LAST_CLICK_ELEM_PARENT:
        if session.last_click is None:
            raise MIGTRuntimeError("NullPointerException")
        return find_parent_div(session.last_click.elem)
    if target is SessOperationTarget.LAST_OPEN:
        if session.last_open is None:
            raise MIGTRuntimeError("NullPointerException")
        return session.last_open.to_string()
    if target is SessOperationTarget.LAST_OPEN_ELEM:
        if session.last_open is None:
            raise MIGTRuntimeError("NullPointerException")
        return session.last_open.elem
    if target is SessOperationTarget.LAST_URL:
        return session.last_url
    raise MIGTRuntimeError("Invalid session operation target")


def _mark_target(
    sop: SessionOperation, session: Session, track: Any
) -> None:
    assert sop.target is not None
    target = sop.target
    if target in (
        SessOperationTarget.LAST_ACTION, SessOperationTarget.LAST_ACTION_ELEM,
    ):
        if session.last_action is None:
            raise MIGTRuntimeError("NullPointerException")
        track.mark(session.last_action, sop.mark_name)
    elif target in (
        SessOperationTarget.LAST_CLICK, SessOperationTarget.LAST_CLICK_ELEM,
    ):
        if session.last_click is None:
            raise MIGTRuntimeError("NullPointerException")
        track.mark(session.last_click, sop.mark_name)
    elif target in (
        SessOperationTarget.LAST_OPEN, SessOperationTarget.LAST_OPEN_ELEM,
    ):
        if session.last_open is None:
            raise MIGTRuntimeError("NullPointerException")
        track.mark(session.last_open, sop.mark_name)
    elif target is SessOperationTarget.ALL_ASSERT:
        for sta in track.actions:
            if sta.is_assert:
                track.mark(sta, sop.mark_name)
    else:
        # Java: TRACK and LAST_URL are invalid mark targets
        raise MIGTRuntimeError("Invalid session operation target")


def execute_session_ops(
    session_operations: list[SessionOperation],
    get_session: Callable[[str], Session],
    vars: list[Var],
    on_before_session_ops: Callable[[], list[Var]] | None = None,
) -> list[Var]:
    """Port of Java ``Operation.executeSessionOps``.

    ``get_session`` mirrors ``Test.getSession`` (raises for undefined names).
    ``on_before_session_ops`` ports the ``ExecuteActiveListener
    .onBeforeExSessionOps`` hook: extra variables injected before each
    operation (None = no hook).
    """
    updated = list(vars)
    for sop in session_operations:
        if on_before_session_ops is not None:
            for var in on_before_session_ops():
                # Java Var has no equals(): contains() is identity-based, so
                # freshly created hook variables are always appended
                updated.append(var)
        session = get_session(sop.from_session)
        track = session.track

        assert sop.action is not None
        if sop.action is SessOperationAction.SAVE:
            assert sop.target is not None
            if sop.target is SessOperationTarget.TRACK:
                stas = track.get_stas_from_markers(
                    sop.at, sop.to, sop.is_from_included, sop.is_to_included,
                )
                value = "\n".join(sta.to_string() for sta in stas)
                if stas:
                    value += "\n"  # Java appends "\n" after every action
            elif sop.target is SessOperationTarget.ALL_ASSERT:
                stas = [sta for sta in track.actions if sta.is_assert]
                value = "\n".join(sta.to_string() for sta in stas)
                if stas:
                    value += "\n"  # Java: value += sa + "\n" per action
            else:
                value = _save_value(sop, session)
            updated.append(Var(sop.as_, value))
        elif sop.action is SessOperationAction.INSERT:
            to_be_added = build_string_with_vars(updated, sop.what)
            track.insert(sop.at, to_be_added)
        elif sop.action is SessOperationAction.MARKER:
            _mark_target(sop, session, track)
        elif sop.action is SessOperationAction.REMOVE:
            if sop.to:
                # Java: remove the marker range via subList(from, to + 1)
                from_indx, to_indx = track.get_stas_index_from_range(
                    sop.at, sop.to, sop.is_from_included, sop.is_to_included,
                )
                if from_indx < 0 or to_indx >= len(track.actions) or from_indx > to_indx:
                    # Java: IndexOutOfBoundsException propagates as an error
                    raise MIGTRuntimeError(
                        f"invalid session operation range [{from_indx}, {to_indx}]"
                    )
                del track.actions[from_indx: to_indx + 1]
            else:
                track.remove(sop.at)
    return updated
