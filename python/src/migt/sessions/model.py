"""Session model (Java ``Session``) — browser-state container for one identity."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from migt.language.track import SessionTrackAction, Track
from migt.messages.http_message import HttpExchange

# Java Session.addMessage: browser traffic whose request-line URL ends with a
# static asset extension is discarded instead of recorded
_ASSET_FILTER = re.compile(
    r"\.gif$|\.jpg$|\.jpeg$|\.svg$|\.png$|\.css$|\.js$|\.webp$|\.ico$|"
    r"\.tiff$|\.bpm$|\.ttf$|\.otf$|\.woff$|\.woff2$|\.eot$|\.txt$"
)


@dataclass
class Session:
    """Java ``Session``: name, listener port, track script and live state.

    ``last_action``/``last_open``/``last_click``/``last_url`` are updated by the
    track executor as it runs (Java's ``ExecuteTrackListener`` callbacks); the
    session-operation save targets read them.
    """

    name: str = ""
    port: str = "8080"  # Java keeps the port as a string, default "8080"
    track: Track = field(default_factory=Track)
    messages: list[HttpExchange] = field(default_factory=list)
    last_action: SessionTrackAction | None = None
    last_open: SessionTrackAction | None = None
    last_click: SessionTrackAction | None = None
    last_url: str = ""

    def set_track_from_string(self, raw_track: str) -> Track:
        """Java ``setTrackFromString``."""
        self.track = Track(raw_track)
        return self.track

    def add_message(
        self, exchange: HttpExchange, filter_assets: bool = False
    ) -> HttpExchange | None:
        """Java ``Session.addMessage``: record browser traffic, optionally
        skipping static-asset requests; returns the stored exchange or None."""
        if filter_assets:
            # Java: first request line, truncated before " HTTP"
            request_line = exchange.headers_req[0] if exchange.headers_req else ""
            url = request_line.split(" HTTP", 1)[0]
            if _ASSET_FILTER.search(url):
                return None
        self.messages.append(exchange)
        return exchange
