"""Tests for the session-track language model (Java Track/SessionTrackAction)."""

import pytest

from migt.errors import MIGTRuntimeError
from migt.language.track import Marker, SessAction, SessionTrackAction, Track


# --- SessionTrackAction.parse ------------------------------------------------------

def test_parse_click_with_content():
    sta = SessionTrackAction.parse("click | id=btn | ")
    assert sta.action is SessAction.CLICK
    assert sta.elem_type == "id"
    assert sta.elem_source == "btn"
    assert not sta.is_assert


def test_parse_open_keeps_raw_elem():
    sta = SessionTrackAction.parse("open | https://x.org/login")
    assert sta.action is SessAction.OPEN
    assert sta.elem == "https://x.org/login"
    assert sta.elem_type == ""


def test_parse_assert_alias_marks_is_assert():
    sta = SessionTrackAction.parse("assert click | id=go")
    assert sta.action is SessAction.CLICK
    assert sta.is_assert is True


def test_parse_clear_cookies_returns_early():
    # Java still requires the separators; elem is simply never read
    sta = SessionTrackAction.parse("clear cookies |")
    assert sta.action is SessAction.CLEAR_COOKIES
    assert sta.elem == ""


def test_parse_set_var_content():
    sta = SessionTrackAction.parse("set var | name | value")
    assert sta.action is SessAction.SET_VAR
    assert sta.elem == "name"
    assert sta.content == "value"


def test_parse_missing_separator_fails():
    with pytest.raises(MIGTRuntimeError, match="invalid session action"):
        SessionTrackAction.parse("click id=btn")


def test_parse_bad_locator_fails():
    with pytest.raises(MIGTRuntimeError, match="invalid session action"):
        SessionTrackAction.parse("click | nolocator")


# --- toString (Java lossy serialization quirks) ------------------------------------

def test_to_string_type_keeps_content():
    sta = SessionTrackAction.parse("type | id=user | hello")
    assert sta.to_string() == "type | id=user | hello"


def test_to_string_click_drops_content():
    sta = SessionTrackAction.parse("click | id=btn | ignored")
    assert sta.to_string() == "click | id=btn |"


def test_to_string_assert_element_bare_name():
    # Java quirk: assert element actions serialize without the element
    sta = SessionTrackAction.parse("assert element content is | id=txt | hi")
    assert sta.to_string() == "assert element content is"


def test_to_string_clear_cookies():
    assert SessionTrackAction.parse("clear cookies |").to_string() == "clear cookies"


def test_roundtrip_click():
    raw = "click | xpath=//div[1] |"
    assert SessionTrackAction.parse(raw).to_string() == raw


# --- Track parsing / markers ---------------------------------------------------------

def test_track_marker_indexes():
    track = Track("open | https://x.org | \nclick | id=a | \nwait | 2 |")
    assert track.index_of_sta_from_marker("M0") == 0
    assert track.index_of_sta_from_marker("ML", start_from_last=True) == 2
    assert track.actions[0].markers == [Marker("M0")]
    assert track.actions[-1].markers == [Marker("ML")]


def test_track_empty():
    track = Track("")
    assert track.actions == []
    assert track.index_of_sta_from_marker("M0") == -1


def test_range_inclusive():
    track = Track("open | https://x | \nclick | id=a | \nclick | id=b | \nwait | 1 |")
    # M0..ML inclusive: all actions
    stas = track.get_stas_from_markers("M0", "ML", True, True)
    assert len(stas) == 4
    # exclusive both ends: only the middle two
    stas = track.get_stas_from_markers("M0", "ML", False, False)
    assert len(stas) == 2


def test_range_from_missing_marker_quirk():
    # Java quirk: with from excluded and the marker missing, -1+1 == 0 passes
    track = Track("click | id=a |")
    assert track.get_stas_index_from_range("nope", "ML", False, True) == (0, 0)


def test_range_invalid_from_marker():
    track = Track("click | id=a |")
    with pytest.raises(MIGTRuntimeError, match="Invalid from marker"):
        track.get_stas_index_from_range("nope", "ML", True, True)


# --- mutation -----------------------------------------------------------------------

def test_mark_and_insert():
    track = Track("open | https://x | \nwait | 1 |")
    track.mark(track.actions[0], "MP")
    assert track.index_of_sta_from_marker("MP") == 0
    track.insert("MP", "click | id=new |")
    assert track.actions[1].elem_source == "new"
    # M0 stays on the first action after updateIndexes
    assert track.index_of_sta_from_marker("M0") == 0


def test_insert_m0_at_front():
    track = Track("click | id=a |")
    track.insert("M0", "open | https://y |")
    assert track.actions[0].action is SessAction.OPEN


def test_insert_multi_line():
    track = Track("open | https://x |")
    track.insert("M0", "click | id=a |\nclick | id=b |")
    assert len(track.actions) == 3


def test_remove_drops_all_marked():
    track = Track("open | https://x | \nclick | id=a | \nclick | id=b |")
    track.mark(track.actions[1], "MD")
    track.mark(track.actions[2], "MD")
    track.remove("MD")
    assert len(track.actions) == 1
    assert track.actions[0].action is SessAction.OPEN
