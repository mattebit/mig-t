"""Neutral HTTP request/response exchange model.

Replaces Java ``HTTPReqRes`` for passive execution. Section accessors are
faithful to the Java semantics the engine relies on:

- headers are raw strings with the request/status line at index 0;
- ``get_head_param`` returns the value after the first ``:`` of the first
  header containing the param (Java ``getHeadParam``);
- ``get_head_regex`` returns the match of the LAST matching header (Java
  keeps overwriting ``res`` in its loop);
- ``get_body_regex`` returns the FIRST match (Java breaks after one find);
- query parsing decodes values (Java ``URLEncodedUtils.parse``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from migt.errors import MIGTRuntimeError

_CRLF = "\r\n"


def _split_message(raw: bytes) -> tuple[list[str], int]:
    """Split a raw HTTP message into (header lines, body offset)."""
    text = raw.decode("utf-8", errors="replace")
    sep = text.find(_CRLF * 2)
    if sep == -1:
        sep = text.find("\n\n")
        if sep == -1:
            return text.splitlines(), 0
    offset = sep + 4 if text[sep:sep + 4] == _CRLF * 2 else sep + 2
    return text[:sep].splitlines(), offset


@dataclass
class HttpExchange:
    """One captured request/response pair (either side may be missing)."""

    request: bytes | None = None
    response: bytes | None = None
    request_url: str = ""
    host: str = ""
    port: int = -1
    protocol: str = ""
    status: int = -1
    index: int = -1
    headers_req: list[str] = field(default_factory=list)
    headers_resp: list[str] = field(default_factory=list)
    body_offset_req: int = 0
    body_offset_resp: int = 0
    matched_messages: list["HttpExchange"] = field(default_factory=list, repr=False)

    @classmethod
    def from_raw(
        cls,
        request: bytes | None,
        response: bytes | None,
        index: int = -1,
        host: str = "",
        port: int = -1,
        protocol: str = "",
        request_url: str = "",
    ) -> "HttpExchange":
        exchange = cls(
            request=request, response=response, index=index,
            host=host, port=port, protocol=protocol, request_url=request_url,
        )
        if request is not None:
            exchange.headers_req, exchange.body_offset_req = _split_message(request)
            if not exchange.request_url:
                exchange.request_url = cls._url_from_request_line(
                    exchange.headers_req[0], host, protocol
                )
        if response is not None:
            exchange.headers_resp, exchange.body_offset_resp = _split_message(response)
            exchange.status = cls._status_from_status_line(exchange.headers_resp[0])
        return exchange

    @staticmethod
    def _url_from_request_line(line: str, host: str, protocol: str) -> str:
        # request line: "METHOD path HTTP/1.1" -> absolute URL
        parts = line.split(" ")
        if len(parts) < 2:
            raise MIGTRuntimeError(f"malformed request line: {line!r}")
        path = parts[1]
        if path.startswith("http://") or path.startswith("https://"):
            return path
        scheme = protocol or "http"
        return f"{scheme}://{host}{path}" if host else path

    @staticmethod
    def _status_from_status_line(line: str) -> int:
        parts = line.split(" ")
        if len(parts) >= 2 and parts[1].isdigit():
            return int(parts[1])
        return -1

    # --- section accessors -------------------------------------------------

    @property
    def is_request(self) -> bool:
        return self.request is not None

    @property
    def is_response(self) -> bool:
        return self.response is not None

    def get_url_header(self) -> str:
        if not self.is_request:
            raise MIGTRuntimeError("called get_url_header on a response message")
        return self.headers_req[0]

    def get_headers(self, is_request: bool) -> list[str]:
        return self.headers_req if is_request else self.headers_resp

    def has_body(self, is_request: bool) -> bool:
        if is_request:
            return self.request is not None and self.body_offset_req != 0
        return self.response is not None and self.body_offset_resp != 0

    def get_body(self, is_request: bool) -> bytes:
        if not self.has_body(is_request):
            raise MIGTRuntimeError("called get_body, but message is not properly initialized")
        raw = self.request if is_request else self.response
        offset = self.body_offset_req if is_request else self.body_offset_resp
        return raw[offset:]

    def get_body_str(self, is_request: bool) -> str:
        return self.get_body(is_request).decode("utf-8", errors="replace")

    def get_head_str(self, is_request: bool) -> str:
        return _CRLF.join(self.get_headers(is_request))

    def get_head_param(self, is_request: bool, param: str) -> str:
        for header in self.get_headers(is_request):
            if param in header:
                return header[header.find(":") + 1:].strip()
        return ""

    def get_head_regex(self, is_request: bool, regex: str) -> str:
        # Java keeps the LAST matching header's group
        res = ""
        for header in self.get_headers(is_request):
            m = re.search(regex, header)
            if m:
                res = m.group(0)
        return res

    def get_body_regex(self, is_request: bool, regex: str) -> str:
        m = re.search(regex, self.get_body_str(is_request))
        return m.group(0) if m else ""

    def get_url_regex(self, regex: str) -> str:
        if not self.is_request:
            raise MIGTRuntimeError("trying to access the url of a response message")
        m = re.search(regex, self.request_url)
        return m.group(0) if m else ""

    def get_url_param(self, param: str, disable_url_decode: bool = False) -> str:
        if not self.is_request:
            raise MIGTRuntimeError("trying to access the url of a response message")
        query = self.request_url.partition("?")[2]
        if disable_url_decode:
            # Java parse_url_query_no_decoding: raw '&'/';'-separated values
            for pair in query.split("&"):
                for sub in pair.split(";"):
                    name, _, value = sub.partition("=")
                    if name == param:
                        return value
            return ""
        from urllib.parse import parse_qsl

        for name, value in parse_qsl(query, keep_blank_values=True):
            if name == param:
                return value
        return ""

    # --- message mutations (Java HTTPReqRes edit methods) --------------------
    #
    # Mutations rebuild the raw message through ``build_message`` like Java,
    # including its Content-Length refresh and its quirks: ``edit_head_param``
    # writes "param: value" verbatim and raises when the param is absent
    # (Java IndexOutOfBounds); ``add_head_parameter`` appends the raw value to
    # the existing header line when the name is already present (Java bug kept
    # for parity).

    def set_url_header(self, url_header: str) -> None:
        if not self.is_request:
            raise MIGTRuntimeError("called set_url_header on a response message")
        self.headers_req[0] = url_header

    def set_headers(self, is_request: bool, headers: list[str]) -> None:
        if is_request:
            self.headers_req = headers
        else:
            self.headers_resp = headers

    def build_message(self, is_request: bool) -> bytes:
        """Java ``build_message``: headers + body with Content-Length refresh."""
        body = self.get_body(is_request)
        built = b""
        content_header = f"Content-Length: {len(body)}".encode()
        content_found = False
        for header in self.get_headers(is_request):
            if "Content-Length:" in header:
                content_found = True
                if len(body) == 0:
                    continue  # found but empty body: header removed
                built += content_header
            else:
                built += header.encode("utf-8")
            built += b"\r\n"
        if not content_found and len(body) != 0:
            built += content_header + b"\r\n"
        built += b"\r\n"
        if len(body) != 0:
            built += body
        return built

    def get_message(self, is_request: bool) -> bytes:
        raw = self.build_message(is_request)
        if is_request:
            self.request = raw
        else:
            self.response = raw
        # rebuild may have inserted/removed a Content-Length line: recompute the
        # body offset (always right after the first blank line of the rebuild).
        # An originally body-less message keeps its marker so has_body stays
        # Java-faithful (Java keeps body_req = null there).
        sep = raw.find(b"\r\n\r\n")
        offset = sep + 4 if sep != -1 else len(raw)
        if is_request and self.has_body(True):
            self.body_offset_req = offset
        elif not is_request and self.has_body(False):
            self.body_offset_resp = offset
        return raw

    def edit_head_param(self, is_request: bool, param: str, new_value: str) -> None:
        headers = self.get_headers(is_request)
        index = next((i for i, header in enumerate(headers) if param in header), -1)
        if index == -1:
            # Java sets headers[-1] -> IndexOutOfBoundsException -> not applicable
            raise MIGTRuntimeError(f"could not find header {param}")
        headers[index] = f"{param}: {new_value}"

    def edit_head_regex(self, is_request: bool, regex: str, new_value: str) -> None:
        headers = self.get_headers(is_request)
        self.set_headers(is_request, [re.sub(regex, new_value, h) for h in headers])

    def add_head_parameter(self, is_request: bool, name: str, value: str) -> None:
        headers = self.get_headers(is_request)
        for index, header in enumerate(headers):
            if header.startswith(f"{name}:"):
                # Java appends the value to the whole header line (no re-set)
                headers[index] = header + value
                return
        headers.append(f"{name}: {value}")

    def remove_head_parameter(self, is_request: bool, name: str) -> None:
        headers = self.get_headers(is_request)
        for index, header in enumerate(headers):
            if name in header:
                del headers[index]
                return

    def set_body(self, is_request: bool, body: bytes | str) -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        raw = self.request if is_request else self.response
        offset = self.body_offset_req if is_request else self.body_offset_resp
        updated = raw[:offset] + data
        if is_request:
            self.request = updated
        else:
            self.response = updated

    def add_body(self, is_request: bool, value: str) -> None:
        """Java ``addBody``: append; on a body-less message the offset is set
        to 1 (Java's hasBody marker) and the body is created."""
        if self.has_body(is_request):
            self.set_body(is_request, self.get_body_str(is_request) + value)
            return
        offset_marker = 1  # Java quirk: marks body present for has_body
        data = value.encode("utf-8")
        if is_request:
            self.body_offset_req = offset_marker
            self.request = (self.request or b"") + data
        else:
            self.body_offset_resp = offset_marker
            self.response = (self.response or b"") + data

    def edit_body_regex(self, is_request: bool, regex: str, new_value: str) -> None:
        self.set_body(is_request, re.sub(regex, new_value, self.get_body_str(is_request), count=1))

    def remove_url_param(self, name: str) -> None:
        """Java ``removeUrlParam``: parse-based, last occurrence removed."""
        from urllib.parse import parse_qsl, quote_plus, urlencode

        if not self.is_request:
            raise MIGTRuntimeError("Trying to access the url of a response message")
        base_url, sep, query = self.request_url.partition("?")
        pairs = parse_qsl(query, keep_blank_values=True)
        indexes = [i for i, (param, _) in enumerate(pairs) if param == name]
        if not indexes:
            raise MIGTRuntimeError(f"Could not find parameter {name} in url")
        del pairs[indexes[-1]]
        new_query = urlencode(pairs, quote_via=quote_plus)
        self._replace_query(query, new_query)
        self.update_headers_with_url()

    def edit_url_param(self, param: str, value: str) -> None:
        """Java ``editUrlParam``: last occurrence wins (Java loop has no break)."""
        from urllib.parse import parse_qsl, quote_plus, urlencode

        if not self.is_request:
            raise MIGTRuntimeError("Trying to access the url of a response message")
        base_url, sep, query = self.request_url.partition("?")
        pairs = parse_qsl(query, keep_blank_values=True)
        indexes = [i for i, (name, _) in enumerate(pairs) if name == param]
        if not indexes:
            raise MIGTRuntimeError(f"Could not find parameter {param} in url")
        pairs[indexes[-1]] = (param, value)
        new_query = urlencode(pairs, quote_via=quote_plus)
        self._replace_query(query, new_query)
        self.update_headers_with_url()

    def add_url_param(self, name: str, value: str) -> None:
        """Java ``addUrlParam``: concatenates the value when the param exists
        (first occurrence), appends the pair otherwise."""
        from urllib.parse import parse_qsl, quote_plus, urlencode

        if not self.is_request:
            raise MIGTRuntimeError("Trying to access the url of a response message")
        base_url, sep, query = self.request_url.partition("?")
        pairs = parse_qsl(query, keep_blank_values=True)
        for index, (param, old_value) in enumerate(pairs):
            if param == name:
                pairs[index] = (name, old_value + value)
                break
        else:
            pairs.append((name, value))
        new_query = urlencode(pairs, quote_via=quote_plus)
        self._replace_query(query, new_query)
        self.update_headers_with_url()

    def edit_url_regex(self, regex: str, new_value: str) -> None:
        """Java ``editUrlRegex``: replaceAll over the complete URL, then the
        headers are refreshed through ``setRequest_url``."""
        new_url = re.sub(regex, new_value, self.request_url)
        self.request_url = new_url
        self.update_headers_with_url()

    def _replace_query(self, old_query: str, new_query: str) -> None:
        # Java replaces the query with a \\Q\\E-quoted regex replacement
        self.request_url = self.request_url.replace(old_query, new_query)

    def update_headers_with_url(self) -> None:
        """Java ``HTTPReqRes.updateHeadersWHurl``: refresh request line + Host."""
        from urllib.parse import urlsplit

        if not self.is_request or not self.request_url:
            raise MIGTRuntimeError("Trying to access the url of a response message")
        if not self.headers_req:
            raise MIGTRuntimeError("Message headers not properly initialized")
        url = urlsplit(self.request_url)
        parts = self.headers_req[0].split(" ")
        if len(parts) < 3:
            raise MIGTRuntimeError("malformed request line")
        new_line = parts[0] + " " + (url.path or "/")
        if url.query:
            new_line += "?" + url.query
        new_line += " " + (url.scheme.upper() if url.scheme else "HTTP") + "/" + parts[2].split("/", 1)[1]
        new_host = "Host: " + url.netloc
        self.headers_req[0] = new_line
        if "Host" in (self.headers_req[1] if len(self.headers_req) > 1 else ""):
            self.headers_req[1] = new_host
        else:
            raise MIGTRuntimeError("could not find Host header in header")
        self.port = url.port if url.port else -1

    # --- message type matching (Java HTTPReqRes.matches_msg_type) ----------

    def matches_msg_type(self, msg_type: Any, is_request: bool) -> bool:
        from migt.checks.evaluator import execute_checks  # local import avoids a cycle

        try:
            if msg_type.get_by_response:
                if not self.is_response:
                    return False
                return execute_checks(msg_type.checks, self, True, [])
            if msg_type.get_by_request:
                if not self.is_response:
                    return False
                return execute_checks(msg_type.checks, self, False, [])
            if is_request != msg_type.msg_to_process_is_request:
                return False
            if not msg_type.is_request and not self.is_response:
                return False
            return execute_checks(msg_type.checks, self, msg_type.is_request, [])
        except Exception:
            # Java swallows every exception here and reports no match
            return False


def update_headers_with_url(message: HttpExchange) -> None:
    """Module-level shim kept for ``migt.operations.decode`` compatibility."""
    message.update_headers_with_url()
