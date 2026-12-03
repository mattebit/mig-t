"""Track executor (Java ``ExecuteTrack``): drives one session's browser through
its track actions, notifying the test-level listener along the way.

Java quirks preserved (see each branch):

- ``last_url`` is read before every action, failures swallowed;
- the two ``onNextSessionAction`` notifications per action (before AND after);
- ``alert`` falls through to cookie clearing when the element is neither
  ``accept`` nor ``dimiss`` (Java's missing ``break`` — including the typo);
- ``assert visible``/``assert clickable`` failures end the track with
  ``assert_done(False)``; NOT-asserts instead succeed through the element
  timeout path (``execute_done(errors=True)``) and fail via ``assert_done
  (False)`` when the element *is* clickable/visible;
- element-content/class/attribute asserts only end the track when they FAIL;
  passing asserts fall through to the next action;
- ``diff`` ends the track when the screenshot EQUALS the shared snapshot,
  ``equals`` when it differs (both via ``execute_done(errors=True)``, the
  3-argument overload — meaning "success" for incorrect-flow tests only);
- the snapshot is a single shared string across every session/test (Java's
  ``static`` field);
- an explicit stop reports completion with ``errors=False`` (Java's
  ``InterruptedException`` falls into the normal completion tail);
- a driver failure reports ``execute_done(errors=True)`` keeping the last URL,
  while parse errors report ``on_error``.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable

from migt.domain.variables import Var
from migt.errors import MIGTRuntimeError
from migt.language.track import SessAction, SessionTrackAction, Track

# Java ExecuteTrack constants
FIND_TIMEOUT = 10.0  # seconds (Java WebDriverWait TIMEOUT = 10)
ALERT_RETRIES = 10  # Java: 10 attempts, 1s apart

# Java's static snapshot, shared by every session and test run
SNAPSHOT: dict[str, str] = {"base64": ""}

# Locators accepted in "elem_type=elem_source" (Java By factory)
_ELEM_TYPE_CONDITION = {
    SessAction.ASSERT_VISIBLE: "visible",
    SessAction.SNAPSHOT: "present",
    SessAction.DIFF: "present",
    SessAction.EQUALS: "present",
}

# Actions that resolve an element (everything except the early-continue ones)
_ELEMENT_ACTIONS = frozenset({
    SessAction.TYPE, SessAction.CLICK, SessAction.SNAPSHOT, SessAction.DIFF,
    SessAction.EQUALS, SessAction.ASSERT_CLICKABLE, SessAction.ASSERT_VISIBLE,
    SessAction.ASSERT_NOT_CLICKABLE, SessAction.ASSERT_NOT_VISIBLE,
    SessAction.ASSERT_ELEM_CONTENT_IS, SessAction.ASSERT_ELEM_CONTENT_HAS,
    SessAction.ASSERT_ELEM_CLASS_IS, SessAction.ASSERT_ELEM_CLASS_HAS,
    SessAction.ASSERT_ELEM_HAS_ATTRIBUTE, SessAction.ASSERT_ELEM_NOT_HAS_ATTRIBUTE,
})


class _TrackStopped(Exception):
    """Java ``InterruptedException``: a stop request interrupted a sleep."""


class _ElementTimeout(Exception):
    """Java ``TimeoutException``: the element could not be focused."""


class _DriverError(Exception):
    """Java ``WebDriverException``: unexpected driver failure."""


@dataclass
class TrackCallbacks:
    """Java ``ExecuteTrackListener`` surface (Python callbacks)."""

    on_next_session_action: Callable[
        [SessionTrackAction | None, SessionTrackAction | None,
         SessionTrackAction | None, str], None
    ]
    on_ask_pause: Callable[[], bool]
    on_ask_stop: Callable[[], bool]
    on_ask_clear_cookie: Callable[[], bool]
    on_update_track: Callable[[], Track | None]
    on_set_var: Callable[[Var], None]
    on_execute_done: Callable[[bool, str], None]  # (errors, current_url)
    on_assert_done: Callable[[bool], None]  # (force_result)
    on_error: Callable[[], None]


class TrackExecutor:
    """Java ``ExecuteTrack`` for one session."""

    def __init__(
        self,
        driver: Any,
        track: Track,
        session_name: str,
        callbacks: TrackCallbacks,
        action_delay: float = 1.0,
        find_timeout: float = FIND_TIMEOUT,
    ):
        self.driver = driver
        self.track = track
        self.session_name = session_name
        self.callbacks = callbacks
        # Java unconditionally sleeps 1s between actions ("Don't delete, it is
        # useful"); injectable only for the offline test-suite
        self.action_delay = action_delay
        self.find_timeout = find_timeout
        self.current_url = ""
        self.last_action: SessionTrackAction | None = None
        self.last_open: SessionTrackAction | None = None
        self.last_click: SessionTrackAction | None = None
        self.last_url = ""
        self.is_in_pause = False
        self._stop_event = threading.Event()

    # --- helpers -----------------------------------------------------------

    def request_stop(self) -> None:
        """Java ``thread.interrupt()``."""
        self._stop_event.set()

    def _sleep(self, seconds: float) -> None:
        if self._stop_event.wait(timeout=seconds):
            raise _TrackStopped()

    def _run_callbacks(self, name: str, *args: Any) -> Any:
        try:
            return getattr(self.callbacks, name)(*args)
        except Exception:  # noqa: BLE001 - Java listeners may throw ParsingException
            raise MIGTRuntimeError(f"listener error in {name}") from None

    # --- main loop -----------------------------------------------------------

    def run(self) -> None:
        """Java ``ExecuteTrack.run`` (blocking; run it on a thread)."""
        start_index = 0
        restart = True
        while restart:
            restart = False
            try:
                i = start_index
                while i < len(self.track.actions):
                    action = self.track.actions[i]
                    self.last_action = action
                    try:
                        self.last_url = self._current_url_safe()
                    except Exception:  # noqa: BLE001 - Java swallows this
                        pass
                    if action.action is SessAction.CLICK:
                        self.last_click = action
                    if action.action is SessAction.OPEN:
                        self.last_open = action
                    self._run_callbacks(
                        "on_next_session_action",
                        self.last_action, self.last_open, self.last_click, self.last_url,
                    )

                    # Java: pause loop in 1s steps, then the inter-action sleep
                    while self._run_callbacks("on_ask_pause"):
                        self._sleep(1.0)
                    if self._run_callbacks("on_ask_stop"):
                        raise _TrackStopped()
                    self._sleep(self.action_delay)

                    current_element = None
                    pages = self.driver.pages()
                    page_index = 0
                    if pages:
                        self.driver.focus(pages[page_index])

                    act = action.action
                    assert act is not None

                    if act is SessAction.WAIT:
                        # Java: Integer.parseInt -> NumberFormatException on the
                        # error path
                        seconds = int(action.elem)
                        self._sleep(seconds)
                        i += 1
                        continue
                    elif act is SessAction.ALERT:
                        # Java checks elem != null, but parse_raw_action always
                        # yields a (possibly empty) string, so the "invalid
                        # alert action" ParsingException is dead code; an empty
                        # or unknown elem simply does nothing to the alert.
                        # Java then falls through into cookie clearing (the
                        # switch has no break) — cookies are cleared after
                        # every alert action.
                        if action.elem in ("accept", "dimiss"):
                            accepted = self.driver.handle_alert(
                                action.elem == "accept", ALERT_RETRIES * 1.0
                            )
                            if not accepted:
                                # Deviation: Java crashes with a
                                # NullPointerException here (null alert), which
                                # kills the thread without callbacks and hangs
                                # ExecuteActives forever; we report a driver
                                # failure instead.
                                raise _DriverError("no alert appeared")
                        self.driver.clear_cookies()
                        i += 1
                        continue
                    elif act is SessAction.CLEAR_COOKIES:
                        self.driver.clear_cookies()
                        i += 1
                        continue
                    elif act is SessAction.OPEN:
                        self.driver.navigate(action.elem)
                        i += 1
                        continue
                    elif act is SessAction.SET_VAR:
                        self._run_callbacks("on_set_var", Var(action.elem, action.content))
                        i += 1
                        continue
                    elif act in _ELEMENT_ACTIONS:
                        condition = _ELEM_TYPE_CONDITION.get(act, "clickable")
                        elem_type = action.elem_type.strip()
                        identifier = action.elem_source.strip()
                        if elem_type not in ("id", "xpath", "link", "name", "class"):
                            # Java default: throw ParsingException
                            raise MIGTRuntimeError("invalid session track command")
                        if not pages:
                            # Java: windows[0] with no windows -> AIOOBE ->
                            # on_error path
                            raise MIGTRuntimeError("no browser window available")
                        # Java: try every window, switching on timeout
                        checked = 0
                        while checked != len(pages):
                            current_element = pages[page_index].find(
                                elem_type, identifier, condition, self.find_timeout,
                            )
                            if current_element is not None:
                                break
                            if page_index < len(pages) - 1:
                                page_index += 1
                            else:
                                page_index = 0
                            self.driver.focus(pages[page_index])
                            checked += 1
                        if current_element is None:
                            if act in (SessAction.ASSERT_CLICKABLE, SessAction.ASSERT_VISIBLE):
                                self._run_callbacks("on_assert_done", False)
                                self.driver.close()
                                return
                            # Java: throw TimeoutException(identifier + " Could
                            # not be focused") -> caught below
                            raise _ElementTimeout(f"{identifier} Could not be focused")
                    else:
                        raise MIGTRuntimeError(
                            f"invalid session track command{action.to_string()}"
                        )

                    if current_element is not None:
                        finished = self._execute_element_action(action, current_element)
                        if finished:
                            return

                    self._run_callbacks(
                        "on_next_session_action",
                        self.last_action, self.last_open, self.last_click, self.last_url,
                    )

                    if self._run_callbacks("on_ask_clear_cookie"):
                        self.driver.clear_cookies()

                    new_track = self._run_callbacks("on_update_track")
                    if new_track is not None and new_track != self.track:
                        last = self.track.actions[i]
                        if last not in new_track.actions:
                            # Java: lastIndexOf(last) == -1 -> ParsingException
                            raise MIGTRuntimeError("Error in resuming the track after edit")
                        start_index = new_track.actions.index(last) + 1
                        restart = True
                        break
                    i += 1
            except _TrackStopped:
                # Java InterruptedException: falls into the completion tail
                pass
            except MIGTRuntimeError:
                # Java ParsingException | NumberFormatException |
                # ArrayIndexOutOfBoundsException
                self._run_callbacks("on_error")
                self.driver.close()
                return
            except _ElementTimeout as exc:
                # Java TimeoutException: done(errors=True) keeping the URL
                self._run_callbacks("on_execute_done", True, self.last_url)
                self.driver.close()
                return
            except Exception as exc:  # noqa: BLE001 - Java WebDriverException
                self._run_callbacks("on_execute_done", True, self.last_url)
                self.driver.close()
                return

        # completion tail (also reached via stop)
        self.current_url = ""
        self.driver.close()
        self._run_callbacks("on_execute_done", False, "")

    def _current_url_safe(self) -> str:
        """Java getCurrentUrl with WebDriverException swallowed."""
        try:
            for page in self.driver.pages():
                url = page.current_url()
                if url:
                    return url
            return ""
        except Exception:  # noqa: BLE001
            return ""

    def _execute_element_action(
        self, action: SessionTrackAction, element: Any
    ) -> bool:
        """Java's post-location switch; returns True when the track ends."""
        act = action.action
        assert act is not None
        callbacks = self.callbacks
        if act is SessAction.CLICK:
            element.click()
        elif act is SessAction.TYPE:
            element.type_text(action.content)
        elif act is SessAction.SNAPSHOT:
            shot = element.screenshot_base64()
            SNAPSHOT["base64"] = shot
            self._save_snapshot_file(shot)
        elif act in (SessAction.DIFF, SessAction.EQUALS):
            shot = element.screenshot_base64()
            self._save_snapshot_file(shot)
            equal = shot == SNAPSHOT["base64"]
            # Java: DIFF equal -> done(errors=True); EQUALS different ->
            # done(errors=True); both use the 3-arg overload
            if (act is SessAction.DIFF and equal) or (
                act is SessAction.EQUALS and not equal
            ):
                self._run_callbacks("on_execute_done", True, self.last_url)
                self.driver.close()
                return True
        elif act in (SessAction.ASSERT_VISIBLE, SessAction.ASSERT_CLICKABLE):
            self._run_callbacks("on_assert_done", True)
            self.driver.close()
            return True
        elif act in (SessAction.ASSERT_NOT_CLICKABLE, SessAction.ASSERT_NOT_VISIBLE):
            self._run_callbacks("on_assert_done", False)
            self.driver.close()
            return True
        elif act is SessAction.ASSERT_ELEM_CONTENT_IS:
            if element.get_text() != action.content:
                self._run_callbacks("on_assert_done", False)
                self.driver.close()
                return True
        elif act is SessAction.ASSERT_ELEM_CONTENT_HAS:
            if action.content not in element.get_text():
                self._run_callbacks("on_assert_done", False)
                self.driver.close()
                return True
        elif act is SessAction.ASSERT_ELEM_CLASS_IS:
            if element.get_attribute("class") != action.content:
                self._run_callbacks("on_assert_done", False)
                self.driver.close()
                return True
        elif act is SessAction.ASSERT_ELEM_CLASS_HAS:
            if action.content not in (element.get_attribute("class") or ""):
                self._run_callbacks("on_assert_done", False)
                self.driver.close()
                return True
        elif act is SessAction.ASSERT_ELEM_HAS_ATTRIBUTE:
            if element.get_attribute(action.content) is None:
                self._run_callbacks("on_assert_done", False)
                self.driver.close()
                return True
        elif act is SessAction.ASSERT_ELEM_NOT_HAS_ATTRIBUTE:
            if element.get_attribute(action.content) is not None:
                self._run_callbacks("on_assert_done", False)
                self.driver.close()
                return True
        return False  # passing element asserts continue the track (Java break)

    @staticmethod
    def _save_snapshot_file(base64_png: str) -> None:
        """Java writes ./snapshot.png (./diff.png); best effort here too."""
        import base64

        try:
            with open("snapshot.png", "wb") as fh:
                fh.write(base64.b64decode(base64_png))
        except Exception:  # noqa: BLE001 - Java's rename failure is ignored
            pass
