"""Session-track language model (Java ``Track``, ``SessionTrackAction``, ``Marker``).

A track is the raw text of user actions, one per line:

    action | elem_type=elem_source | content

``SessionTrackAction`` parses/serializes one action, ``Track`` parses the whole
script and maintains the ``M0`` (first) / ``ML`` (last) markers used by session
operations to address ranges.

Java quirks preserved (faithfulness policy):

- ``toString`` re-serializes actions lossy-ly exactly as Java does: only
  ``type`` actions append their content, ``set var`` includes it, and the four
  ``assert element *`` actions serialize to the bare action name because Java's
  second ``switch`` simply has no case for them;
- ``Track.getStasIndexFromRange`` only validates the *computed* from-index:
  with ``from`` excluded and the marker missing, Java gets ``-1 + 1 == 0`` and
  silently starts the range at 0 (we keep the same arithmetic);
- ``insert`` places the new action after the marker's first occurrence
  searching from the start; ``remove`` loops removing the first marked action
  until none is left;
- an empty raw script produces an empty track (no markers — Java skips
  ``updateIndexes`` for the ``Track("")`` default constructor).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from migt.errors import MIGTRuntimeError


class SessAction(Enum):
    """Java ``SessionOperation.SessAction``."""

    CLICK = "click"
    OPEN = "open"
    TYPE = "type"
    SNAPSHOT = "snapshot"
    DIFF = "diff"
    EQUALS = "equals"
    WAIT = "wait"
    SET_VAR = "set var"
    CLEAR_COOKIES = "clear cookies"
    ASSERT_CLICKABLE = "assert clickable"
    ASSERT_NOT_CLICKABLE = "assert not clickable"
    ASSERT_VISIBLE = "assert visible"
    ASSERT_NOT_VISIBLE = "assert not visible"
    ASSERT_ELEM_CONTENT_IS = "assert element content is"
    ASSERT_ELEM_CONTENT_HAS = "assert element content has"
    ASSERT_ELEM_CLASS_IS = "assert element class is"
    ASSERT_ELEM_CLASS_HAS = "assert element class has"
    ASSERT_ELEM_HAS_ATTRIBUTE = "assert element has attribute"
    ASSERT_ELEM_NOT_HAS_ATTRIBUTE = "assert element not has attribute"
    ALERT = "alert"

    @staticmethod
    def from_string(s: str) -> "SessAction":
        """Java ``SessAction.getFromString`` (aliases kept)."""
        table = {
            "assert click": SessAction.CLICK,
            "click": SessAction.CLICK,
            "open": SessAction.OPEN,
            "assert open": SessAction.OPEN,  # Java: just an alias of open
            "type": SessAction.TYPE,
            "snapshot": SessAction.SNAPSHOT,
            "diff": SessAction.DIFF,
            "equals": SessAction.EQUALS,
            "wait": SessAction.WAIT,
            "set var": SessAction.SET_VAR,
            "clear cookies": SessAction.CLEAR_COOKIES,
            "assert clickable": SessAction.ASSERT_CLICKABLE,
            "assert not clickable": SessAction.ASSERT_NOT_CLICKABLE,
            "assert visible": SessAction.ASSERT_VISIBLE,
            "assert not visible": SessAction.ASSERT_NOT_VISIBLE,
            "assert element content is": SessAction.ASSERT_ELEM_CONTENT_IS,
            "assert element content has": SessAction.ASSERT_ELEM_CONTENT_HAS,
            "assert element class is": SessAction.ASSERT_ELEM_CLASS_IS,
            "assert element class has": SessAction.ASSERT_ELEM_CLASS_HAS,
            "assert element has attribute": SessAction.ASSERT_ELEM_HAS_ATTRIBUTE,
            "assert element not has attribute": SessAction.ASSERT_ELEM_NOT_HAS_ATTRIBUTE,
            "alert": SessAction.ALERT,
        }
        try:
            return table[s]
        except KeyError:
            # Java message: invalid session action "..."
            raise MIGTRuntimeError(f'Invalid session action "{s}"') from None


# Element locators accepted in ``elem_type`` (Java ExecuteTrack's By factory).
ELEM_TYPES = frozenset({"id", "xpath", "link", "name", "class"})

# Java toString: actions serialized with "elem_type=elem_source".
_ELEM_ACTIONS = frozenset({
    SessAction.TYPE, SessAction.CLICK, SessAction.SNAPSHOT, SessAction.DIFF,
    SessAction.EQUALS, SessAction.ASSERT_CLICKABLE, SessAction.ASSERT_VISIBLE,
    SessAction.ASSERT_NOT_VISIBLE, SessAction.ASSERT_NOT_CLICKABLE,
})
# Actions whose elem stays whole (no "elem_type=elem_source" split).
_RAW_ELEM_ACTIONS = frozenset({
    SessAction.OPEN, SessAction.WAIT, SessAction.ALERT, SessAction.SET_VAR,
})
# Actions serialized as " | elem |" (Java second switch).
_PLAIN_ACTIONS = frozenset({SessAction.OPEN, SessAction.WAIT, SessAction.ALERT})


@dataclass
class Marker:
    """Java ``Marker``: identity by name (equals uses the name only)."""

    name: str

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Marker) and other.name == self.name

    def __hash__(self) -> int:
        return hash(self.name)


@dataclass
class SessionTrackAction:
    """One user action in a session track (Java ``SessionTrackAction``)."""

    action: SessAction | None = None
    elem_type: str = ""
    elem_source: str = ""
    elem: str = ""
    content: str = ""
    markers: list[Marker] = field(default_factory=list)
    is_assert: bool = False

    @classmethod
    def parse(cls, raw_action: str) -> "SessionTrackAction":
        """Java ``SessionTrackAction(String)`` / ``parse_raw_action``."""
        action = cls()
        parts = raw_action.split("|")
        if len(parts) < 2 or len(parts) > 3:
            raise MIGTRuntimeError(f'invalid session action "{raw_action}"')
        head = parts[0].strip()
        # Java sets isAssert before resolving the action name
        action.is_assert = "assert" in head
        action.action = SessAction.from_string(head)
        if action.action is SessAction.CLEAR_COOKIES:
            return action  # Java returns early: no elem part
        action.elem = parts[1].strip()
        if action.action not in _RAW_ELEM_ACTIONS:
            try:
                action.elem_type, action.elem_source = action.elem.split("=", 1)
            except ValueError:
                # Java: ArrayIndexOutOfBoundsException -> ParsingException
                raise MIGTRuntimeError(f'invalid session action "{raw_action}"') from None
        if len(parts) == 3:
            action.content = parts[2].strip()
        return action

    def to_string(self) -> str:
        """Java ``toString`` — lossy re-serialization (quirks in module doc)."""
        assert self.action is not None
        res = self.action.value
        if self.action in _PLAIN_ACTIONS:
            res += f" | {self.elem} |"
        elif self.action is SessAction.SET_VAR:
            res += f" | {self.elem} | {self.content} |"
        elif self.action in _ELEM_ACTIONS:
            res += f" | {self.elem_type}={self.elem_source} |"
            if self.action is SessAction.TYPE:
                res += f" {self.content}"
        # CLEAR_COOKIES and the four assert-element actions serialize bare
        return res

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SessionTrackAction):
            return NotImplemented
        return (
            self.is_assert == other.is_assert
            and self.action == other.action
            and self.elem_type == other.elem_type
            and self.elem_source == other.elem_source
            and self.elem == other.elem
            and self.content == other.content
            and self.markers == other.markers
        )


def _update_indexes(track: list[SessionTrackAction]) -> None:
    """Java ``Track.updateIndexes``: M0 on the first action, ML on the last."""
    for sta in track:
        sta.markers = [m for m in sta.markers if m.name not in ("M0", "ML")]
    if track:
        track[0].markers.append(Marker("M0"))
        track[-1].markers.append(Marker("ML"))


class Track:
    """A parsed session-track script (Java ``Track``)."""

    def __init__(self, raw: str = ""):
        self.actions: list[SessionTrackAction] = []
        raw = raw.strip()
        if not raw:
            # Java Track(""): empty track, updateIndexes skipped
            return
        for row in raw.split("\n"):
            self.actions.append(SessionTrackAction.parse(row))
        _update_indexes(self.actions)

    # -- marker addressing ------------------------------------------------------

    def index_of_sta_from_marker(self, marker_name: str, start_from_last: bool = False) -> int:
        """Index of the (first/last) action carrying ``marker_name``; -1 if absent."""
        if not self.actions:
            return -1
        if start_from_last:
            for indx in range(len(self.actions) - 1, -1, -1):
                if Marker(marker_name) in self.actions[indx].markers:
                    return indx
            return -1
        for indx, sta in enumerate(self.actions):
            if Marker(marker_name) in sta.markers:
                return indx
        return -1

    def get_stas_index_from_range(
        self, marker_from: str, marker_to: str,
        is_from_included: bool, is_to_included: bool,
    ) -> tuple[int, int]:
        """Java ``getStasIndexFromRange`` arithmetic, quirks included."""
        indx_from = (
            self.index_of_sta_from_marker(marker_from, False)
            if is_from_included
            else self.index_of_sta_from_marker(marker_from, False) + 1
        )
        indx_to = (
            self.index_of_sta_from_marker(marker_to, True)
            if is_to_included
            else self.index_of_sta_from_marker(marker_to, True) - 1
        )
        if indx_from == -1:
            raise MIGTRuntimeError("Invalid from marker")
        return indx_from, indx_to

    def get_stas_from_markers(
        self, marker_from: str, marker_to: str,
        is_from_included: bool, is_to_included: bool,
    ) -> list[SessionTrackAction]:
        """Java ``getStasFromMarkers``."""
        indx_from, indx_to = self.get_stas_index_from_range(
            marker_from, marker_to, is_from_included, is_to_included,
        )
        # Java walks act_indx from indx_from to indx_to inclusive; a negative
        # upper bound yields nothing (Java would throw; we slice safely)
        return self.actions[indx_from: indx_to + 1]

    # -- mutation (session operations) -------------------------------------------

    def mark(self, to_be_marked: SessionTrackAction, marker_name: str) -> None:
        """Java ``Track.mark``: mark an existing action instance."""
        try:
            indx = self.actions.index(to_be_marked)
        except ValueError:
            # Java message: cannot find the action (not yet occurred?)
            raise MIGTRuntimeError(
                "Cannot find previous action, maybe not yet occurred?"
            ) from None
        self.actions[indx].markers.append(Marker(marker_name))
        _update_indexes(self.actions)

    def insert(self, at: str, to_be_inserted: str) -> None:
        """Java ``Track.insert(Marker, String)``: after the marker's first
        occurrence (``M0`` inserts at index 0); multi-line strings insert
        one action per line."""
        indx = self.index_of_sta_from_marker(at, False) + 1
        if at == "M0":
            indx = 0
        if "\n" in to_be_inserted:
            for line in to_be_inserted.split("\n"):
                self.actions.insert(indx, SessionTrackAction.parse(line))
                indx += 1
        else:
            self.actions.insert(indx, SessionTrackAction.parse(to_be_inserted))
        _update_indexes(self.actions)

    def remove(self, at: str) -> None:
        """Java ``Track.remove(Marker)``: drop every action carrying the marker."""
        while True:
            indx = self.index_of_sta_from_marker(at, False)
            if indx == -1:
                break
            del self.actions[indx]
        _update_indexes(self.actions)

    def to_string(self) -> str:
        """Java ``toString``: one serialized action per line."""
        return "\n".join(sta.to_string() for sta in self.actions)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Track) and self.actions == other.actions
