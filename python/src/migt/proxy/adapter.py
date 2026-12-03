"""Flow adapter between mitmproxy and the neutral engine model.

Ports of the Burp-specific behaviors (``BurpExtender.processProxyMessage`` and
``IExtensionHelpers``) reduced to pure transport concerns — no check or
test-language semantics live here:

- serialize ``flow.request``/``flow.response`` into the raw-byte form the
  engine's ``HttpExchange`` consumes (replaces
  ``helpers.analyzeRequest``/``analyzeResponse`` plus ``getBytes``);
- ``listener_port`` reproduces Burp's
  ``proxy_message.getListenerInterface().split(":")[1]``: the local socket the
  client connected to decides the session (port-per-session compatibility
  mode, migration plan §5.4);
- ``apply_decision`` reproduces ``messageInfo.setRequest/setResponse`` and
  ``setInterceptAction(ACTION_DROP)``: write edited raw bytes back onto the
  flow, or kill it.

mitmproxy is never imported: the mitmproxy message duck-type used here is
``method``/``path``/``http_version``/``headers``/``raw_content`` for requests
and ``status_code``/``reason``/``http_version``/``headers``/``raw_content``
for responses.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from migt.messages.http_message import HttpExchange

_CRLF = "\r\n"


def serialize_request(message: Any) -> bytes:
    """Render a mitmproxy request message as raw HTTP bytes."""
    line = f"{message.method} {message.path} {message.http_version}".encode("latin-1")
    headers = b"".join(
        f"{key}: {value}".encode("latin-1") + b"\r\n"
        for key, value in message.headers.items()
    )
    content = message.raw_content
    if content is None:
        content = b""
    return line + b"\r\n" + headers + b"\r\n" + content


def serialize_response(message: Any) -> bytes:
    """Render a mitmproxy response message as raw HTTP bytes."""
    reason = message.reason
    if not reason:
        try:
            reason = HTTPStatus(message.status_code).phrase
        except ValueError:
            reason = ""
    line = (
        f"{message.http_version} {message.status_code} {reason}"
    ).encode("latin-1")
    headers = b"".join(
        f"{key}: {value}".encode("latin-1") + b"\r\n"
        for key, value in message.headers.items()
    )
    content = message.raw_content
    if content is None:
        content = b""
    return line + b"\r\n" + headers + b"\r\n" + content


def listener_port(flow: Any) -> int | None:
    """Local listener port the flow arrived on (Burp ``getListenerInterface``).

    mitmproxy exposes it through ``flow.client_conn.sockname`` (the local
    address of the accepted connection). ``flow.listen_port`` is accepted as a
    synthetic attribute so tests and future routing modes can override it.
    """
    override = getattr(flow, "listen_port", None)
    if override is not None:
        return int(override)
    client_conn = getattr(flow, "client_conn", None)
    sockname = getattr(client_conn, "sockname", None) if client_conn else None
    if sockname is not None:
        return int(sockname[1])
    return None


def flow_to_exchange(
    flow: Any,
    session: str = "",
    capture_id: int = 0,
) -> HttpExchange:
    """Build the neutral ``HttpExchange`` for a mitmproxy ``HTTPFlow``."""
    request_msg = flow.request
    response_msg = getattr(flow, "response", None)

    host = getattr(request_msg, "host", "") or ""
    port = int(getattr(request_msg, "port", -1) or -1)
    protocol = getattr(request_msg, "scheme", "") or ""
    path = getattr(request_msg, "path", "")
    if host and port > 0 and path:
        request_url = f"{protocol}://{host}:{port}{path}"
    else:
        request_url = ""

    exchange = HttpExchange.from_raw(
        request=serialize_request(request_msg) if request_msg is not None else None,
        response=serialize_response(response_msg) if response_msg is not None else None,
        index=capture_id,
        host=host,
        port=port,
        protocol=protocol,
        request_url=request_url,
    )
    exchange.matched_messages = []  # keep explicit: fresh capture, no matches yet
    return exchange


class Decision(enum.Enum):
    """What the engine decided to do with an intercepted flow (plan §5.5)."""

    PASS = "pass"
    MODIFY = "modify"
    DROP = "drop"
    ERROR = "error"


@dataclass
class FlowEdit:
    """Raw replacement bytes for one side of a flow (None = leave as is)."""

    request: bytes | None = None
    response: bytes | None = None


def _split_head_body(raw: bytes) -> tuple[list[bytes], bytes]:
    sep = raw.find(b"\r\n\r\n")
    if sep == -1:
        sep = raw.find(b"\n\n")
        if sep == -1:
            return raw.splitlines(), b""
        return raw[:sep].splitlines(), raw[sep + 2:]
    return raw[:sep].splitlines(), raw[sep + 4:]


def apply_request_bytes(message: Any, raw: bytes) -> None:
    """Write a raw request onto a mitmproxy request message.

    Equivalent of ``messageInfo.setRequest``: the start line, every header and
    the content are replaced; duplicates and casing are taken from ``raw``.
    """
    lines, body = _split_head_body(raw)
    parts = lines[0].decode("latin-1").split(" ")
    message.method = parts[0]
    message.path = parts[1]
    message.http_version = parts[2]
    message.headers.clear()
    for line in lines[1:]:
        key, _, value = line.decode("latin-1").partition(":")
        message.headers[key.strip()] = value.strip()
    # raw_content, not content: content would re-encode per content-encoding;
    # raw replacement matches Burp's byte-level setRequest semantics.
    message.raw_content = body


def apply_response_bytes(message: Any, raw: bytes) -> None:
    """Write a raw response onto a mitmproxy response message."""
    lines, body = _split_head_body(raw)
    version, _, rest = lines[0].decode("latin-1").partition(" ")
    code, _, reason = rest.partition(" ")
    message.http_version = version
    message.status_code = int(code)
    message.reason = reason
    message.headers.clear()
    for line in lines[1:]:
        key, _, value = line.decode("latin-1").partition(":")
        message.headers[key.strip()] = value.strip()
    message.raw_content = body  # byte-level replacement (see apply_request_bytes)


def apply_decision(flow: Any, decision: Decision, edit: FlowEdit | None = None) -> bool:
    """Apply an engine decision to a live flow; return True if bytes changed.

    Java parity: ``processMatchedMsg`` only calls ``setRequest``/``setResponse``
    when the bytes actually differ, and ``ACTION_DROP`` kills the flow.
    """
    if decision is Decision.DROP:
        flow.kill()
        return False

    changed = False
    if edit is not None and edit.request is not None:
        current = serialize_request(flow.request)
        if current != edit.request:
            apply_request_bytes(flow.request, edit.request)
            changed = True
    if edit is not None and edit.response is not None:
        current = serialize_response(flow.response)
        if current != edit.response:
            apply_response_bytes(flow.response, edit.response)
            changed = True
    return changed
