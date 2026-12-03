"""Decode operations for the MIG-T Python engine (Java ``DecodeOperation``).

Ports the decode/encode pipelines, parameter extraction, JWT parsing and
check execution inside decode operations, plus the write-back path (Java
``exporter``).

Documented deviations (migration plan §10):
- Java's ``exporter`` permanently reverses the ``encodings`` field (a latent
  bug that breaks repeated execution); here the original order is kept and a
  copy is reversed per write-back.
- ``jwt check sig`` and edits inside decode operations raise
  ``NotImplementedError`` until their phases land.
"""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from typing import Any
from urllib.parse import quote_plus, unquote_plus

from migt.checks.evaluator import Check
from migt.domain.variables import Var
from migt.errors import MIGTRuntimeError
from migt.language.jsonpath import JSONPathNotFound, evaluate_json_path
from migt.messages.http_message import HttpExchange
from migt.operations.edit_ops import EditOperation
from migt.operations.jwt_model import JWT

DECODE_FROM_MESSAGE = ("head", "body", "url")
DECODE_FROM_JWT = ("jwt header", "jwt payload", "jwt signature")


def _b64std_decode(text: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MIGTRuntimeError(f"invalid base64 content: {exc}") from exc


def _b64std_encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def decode(encodings: list[str], encoded: str) -> str:
    """Java ``DecodeOperation.decode``: base64 = standard, deflate = raw inflate."""
    if encoded == "":
        return ""
    actual: str = encoded
    actual_b: bytes | None = None
    is_string = True

    for encoding in encodings:
        if encoding == "base64":
            actual_b = _b64std_decode(actual if is_string else actual_b.decode("utf-8"))
            is_string = False
        elif encoding == "url":
            if is_string:
                actual = unquote_plus(actual, errors="replace")
            else:
                actual = unquote_plus(actual_b.decode("utf-8"), errors="replace")
                is_string = True
        elif encoding == "deflate":
            # Java ignores the gzip flag: both attempts raw-inflate
            data = actual.encode("utf-8") if is_string else actual_b
            try:
                actual_b = zlib.decompress(data, -15)
            except zlib.error as exc:
                raise MIGTRuntimeError(f"deflate decompression failed: {exc}") from exc
            is_string = False
        else:
            raise MIGTRuntimeError(f"unknown encoding: {encoding}")

    return actual if is_string else actual_b.decode("utf-8")


def encode(encodings: list[str], decoded: str) -> str:
    """Java ``DecodeOperation.encode`` for the string-start state used by write-back."""
    actual = decoded
    for encoding in encodings:
        if encoding == "base64":
            actual = _b64std_encode(actual.encode("utf-8"))
        elif encoding == "url":
            # Java URLEncoder: form encoding, unreserved set is A-Za-z0-9.-*_
            actual = quote_plus(actual, safe="*-._")
        elif encoding == "deflate":
            raise NotImplementedError(
                "encode ending on a deflate/bytes state is not supported (matches a Java bug); "
                "write-backs end on base64/url in supported tests"
            )
        else:
            raise MIGTRuntimeError(f"unknown encoding: {encoding}")
    return actual


def remove_newline(s: str) -> str:
    # Java removes only "\n", keeping "\r"
    return s.replace("\n", "")


def check_json_strings_equals(s1: str, s2: str) -> bool:
    """Java ``Tools.check_json_strings_equals``: JSON semantic equality."""
    try:
        return json.loads(s1) == json.loads(s2)
    except (json.JSONDecodeError, TypeError):
        return s1 == s2


class OperationAPI:
    """API exposing a message + vars to operation modules (Java ``Operation_API``)."""

    def __init__(self, message: HttpExchange, is_request: bool, vars: list[Var] | None = None):
        self.message = message
        self.is_request = is_request
        self.vars: list[Var] = vars if vars is not None else []


class DecodeAPI:
    """API exposing a decoded value to nested decode ops/edits/checks
    (Java ``DecodeOperation_API``: ``type`` picks which field is live)."""

    def __init__(self, jwt: JWT | None = None, txt: str = "", xml: str = "", type: str = "jwt"):
        self.type = type  # "jwt" | "none" | "xml"
        self.jwt = jwt
        self.txt = txt
        self.xml = xml


class DecodeOperation:
    """Runtime decode operation (mirrors Java ``DecodeOperation``)."""

    def __init__(self, decode_json: dict[str, Any]):
        self.type: str = decode_json.get("type") or "none"
        self.decode_target: str = decode_json.get("decode param", decode_json.get("decode regex", ""))
        self.is_regex = "decode regex" in decode_json
        self.encodings: list[str] = decode_json.get("encodings", [])
        self.from_: str = decode_json.get("from", "")
        self.check_jwt = "jwt check sig" in decode_json
        self.checks = [Check(c) for c in decode_json.get("checks", [])]
        self.edit_operations = decode_json.get("edits", [])
        self.decode_operations = [DecodeOperation(d) for d in decode_json.get("decode operations", [])]
        self.decoded_content = ""
        self.jwt = JWT()
        self.result = True
        self.applicable = False

    # --- extraction + decode (Java decodeParam / nested path) ---------------

    def decode_param_from_message(self, message: HttpExchange, is_request: bool) -> str:
        if self.is_regex:
            if self.from_ == "head":
                raw = message.get_head_regex(is_request, self.decode_target)
            elif self.from_ == "body":
                raw = message.get_body_regex(is_request, self.decode_target)
            elif self.from_ == "url":
                raw = message.get_url_regex(self.decode_target)
            else:
                raise MIGTRuntimeError(f"invalid decode operation from '{self.from_}'")
        else:
            if self.from_ == "head":
                raw = message.get_head_param(is_request, self.decode_target)
            elif self.from_ == "body":
                # Java quirk: non-regex body extraction still uses the regex getter
                raw = message.get_body_regex(is_request, self.decode_target)
            elif self.from_ == "url":
                raw = message.get_url_param(self.decode_target)
            else:
                raise MIGTRuntimeError(f"invalid decode operation from '{self.from_}'")
        return remove_newline(decode(self.encodings, raw))

    def make_api(self) -> "DecodeAPI":
        """Java ``DecodeOperation.getAPI``: build the API for this op's type."""
        if self.type == "jwt":
            return DecodeAPI(jwt=self.jwt, type="jwt")
        if self.type == "xml":
            return DecodeAPI(xml=self.decoded_content, type="xml")
        return DecodeAPI(txt=self.decoded_content, type="none")

    def decode_from_jwt_section(self, parent_api: "DecodeAPI") -> str:
        """Java ``DecodeOperation_API.getDecodedContent`` semantics: recursion
        only works from a JWT-typed parent."""
        if parent_api.type != "jwt":
            raise MIGTRuntimeError(
                f"cannot decode in a jwt {self.from_.replace('jwt ', '')} "
                "if previous decode was not a jwt"
            )
        parent_jwt = parent_api.jwt
        section = {
            "jwt header": parent_jwt.header,
            "jwt payload": parent_jwt.payload,
            "jwt signature": parent_jwt.signature,
        }.get(self.from_)
        if section is None:
            raise MIGTRuntimeError(
                "the from you selected in the recursive decode operation is not supported"
            )
        if self.is_regex:
            m = re.search(self.decode_target, section)
            if not m:
                return None  # Java: applicable=false, result=false, return
            return decode(self.encodings, m.group(0))
        try:
            import json as _json

            document = _json.loads(section)
            found = evaluate_json_path(document, self.decode_target)
        except (JSONPathNotFound, _json.JSONDecodeError) as exc:
            if isinstance(exc, JSONPathNotFound):
                return None
            raise MIGTRuntimeError(f"recursive decode over invalid JSON section: {exc}") from exc
        return decode(self.encodings, found if isinstance(found, str) else str(found))

    # --- execution (Java DecodeOperation.execute) ---------------------------

    def execute(self, api: OperationAPI | DecodeAPI, vars: list[Var]) -> None:
        if isinstance(api, DecodeAPI):
            content = self.decode_from_jwt_section(api)
            if content is None:
                # Java: applicable=false, result=false and early return
                self.applicable = False
                self.result = False
                return
            self.decoded_content = content
        else:
            self.decoded_content = self.decode_param_from_message(api.message, api.is_request)

        if self.type == "jwt":
            self.jwt.parse(self.decoded_content)
            if self.check_jwt:
                raise NotImplementedError(
                    "jwt check sig requires the crypto extra (planned later phase)"
                )

        # Java: Tools.executeEditOps over edits, then nested decode ops
        for eop_json in self.edit_operations:
            eop = EditOperation(eop_json)
            child_api = self.make_api()
            eop.execute(child_api, vars)
            self._absorb_child(eop)
            # Java setAPI: values edited by the edit op flow back into this op
            self._absorb_api(child_api)
            if not (self.applicable and self.result):
                return

        # Java: Tools.executeDecodeOps over nested ops, then checks. Java's
        # exporter round-trip propagates nothing here (the child's API copy is
        # returned unchanged), except through the shared JWT object.
        for child in self.decode_operations:
            child.execute(self.make_api(), vars)
            self._absorb_child(child)
            if child.result is False:
                break

        for check in self.checks:
            if self.type == "jwt":
                ok = check.execute_json(self._jwt_sections(), vars)
            else:
                # Java: check execution against a NONE-type decode op is a
                # no-op that leaves result/applicable at their defaults
                ok = check.result
            self._absorb_check(check, ok)
            if check.result is False:
                break

        if self.type == "jwt":
            # Java rebuilds the JWT before the exporter re-encodes it
            self.decoded_content = self.jwt.build()
        self.applicable = True

    def _jwt_sections(self) -> dict[str, str]:
        return {"header": self.jwt.header, "payload": self.jwt.payload, "signature": self.jwt.signature}

    def _absorb_child(self, child: "DecodeOperation | EditOperation") -> None:
        # Java Module.setResult propagation
        if not child.applicable:
            self.applicable = False
            self.result = False
        elif child.result is False:
            self.result = False

    def _absorb_api(self, api: "DecodeAPI") -> None:
        """Java ``DecodeOperation.setAPI``: values edited by a child edit op
        flow back into this op's state."""
        if self.type == "jwt" and api.jwt is not None:
            self.jwt = api.jwt
        elif self.type == "none":
            self.decoded_content = api.txt
        elif self.type == "xml":
            self.decoded_content = api.xml

    def _absorb_check(self, check: Check, ok: bool) -> None:
        if not check.applicable:
            self.applicable = False
            self.result = False
        elif not ok:
            self.result = False

    # --- write back into the message (Java exporter) ------------------------

    def write_back(self, api: OperationAPI) -> None:
        if self.from_ in DECODE_FROM_JWT:
            raise MIGTRuntimeError("invalid from section in decode operation should be a message section")
        encoded = encode(list(reversed(self.encodings)), self.decoded_content)
        message, is_request = api.message, api.is_request
        if self.from_ == "head":
            if self.is_regex:
                self._edit_head_regex(message, is_request, self.decode_target, encoded)
            else:
                self._edit_head_param(message, is_request, self.decode_target, encoded)
        elif self.from_ == "body":
            self._edit_body_regex(message, is_request, self.decode_target, encoded)
        elif self.from_ == "url":
            if self.is_regex:
                self._edit_url_regex(message, self.decode_target, encoded)
            else:
                self._edit_url_param(message, self.decode_target, encoded)

    @staticmethod
    def _edit_head_param(message: HttpExchange, is_request: bool, param: str, new_value: str) -> None:
        headers = message.get_headers(is_request)
        for i, header in enumerate(headers):
            if param in header:
                # Java sets "param: value" verbatim, dropping original casing
                headers[i] = f"{param}: {new_value}"
                break
        else:
            # Java headers.set(-1, ...) -> IndexOutOfBounds -> not applicable
            raise MIGTRuntimeError(f"could not find header {param}")

    @staticmethod
    def _edit_head_regex(message: HttpExchange, is_request: bool, regex: str, new_value: str) -> None:
        headers = message.get_headers(is_request)
        updated = [re.sub(regex, new_value, h) for h in headers]
        if is_request:
            message.headers_req = updated
        else:
            message.headers_resp = updated

    @staticmethod
    def _edit_body_regex(message: HttpExchange, is_request: bool, regex: str, new_value: str) -> None:
        body = message.get_body_str(is_request)
        new_body = re.sub(regex, new_value, body, count=1)
        raw = message.request if is_request else message.response
        offset = message.body_offset_req if is_request else message.body_offset_resp
        updated = raw[:offset] + new_body.encode("utf-8")
        if is_request:
            message.request = updated
        else:
            message.response = updated

    @staticmethod
    def _edit_url_regex(message: HttpExchange, regex: str, new_value: str) -> None:
        # Java exporter: editUrlRegex -> setRequest_url -> updateHeadersWHurl
        message.edit_url_regex(regex, new_value)

    @staticmethod
    def _edit_url_param(message: HttpExchange, param: str, new_value: str) -> None:
        # Java exporter: editUrlParam (parse-based, last occurrence wins)
        message.edit_url_param(param, new_value)


def _update_headers_with_url(message: HttpExchange) -> None:
    """Deprecated shim: moved to ``HttpExchange.update_headers_with_url``; kept
    so existing imports keep working."""
    message.update_headers_with_url()
