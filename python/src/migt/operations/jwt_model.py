"""Minimal JWT model for decode operations (Java ``JWT`` parse/build subset).

Only the parts passive execution needs: parse into header/payload/signature
strings and rebuild without re-signing. Signature verification (``jwt check
sig``) requires the crypto extra and is deferred to a later phase.
"""

from __future__ import annotations

import base64
import binascii
import json

from migt.errors import MIGTRuntimeError


def _b64url_decode(part: str) -> bytes:
    # JWT segments use base64url without padding; be tolerant of padding
    padding = "=" * (-len(part) % 4)
    try:
        return base64.urlsafe_b64decode(part + padding)
    except (binascii.Error, ValueError) as exc:
        raise MIGTRuntimeError(f"invalid base64url segment in jwt: {exc}") from exc


class JWT:
    """Parsed JWT: header/payload as JSON text, signature as base64url text."""

    def __init__(self) -> None:
        self.raw = ""
        self.header = ""
        self.payload = ""
        self.signature = ""
        self.header_original = ""

    def parse(self, raw_jwt: str) -> None:
        self.raw = raw_jwt
        parts = raw_jwt.split(".")
        if len(parts) != 3:
            raise MIGTRuntimeError(f"Error while parsing jwt: expected 3 dot-separated segments, got {len(parts)}")
        header_b64, payload_b64, signature_b64 = parts
        self.header_original = header_b64
        try:
            header_text = _b64url_decode(header_b64).decode("utf-8")
            payload_text = _b64url_decode(payload_b64).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise MIGTRuntimeError(f"Error parsing jwt segments: {exc}") from exc
        try:
            json.loads(header_text)
            json.loads(payload_text)
        except json.JSONDecodeError as exc:
            raise MIGTRuntimeError(f"Error parsing jwt: header/payload is not JSON: {exc}") from exc
        self.header = header_text
        self.payload = payload_text
        self.signature = signature_b64

    def build(self) -> str:
        """Java ``JWT.build`` without signing.

        Note the faithful quirk: the payload is re-encoded with standard
        base64 (padded, not URL-safe) exactly like Java does; the original
        header segment is reused when the header text is unchanged.
        """
        if not self.header or not self.payload:
            raise MIGTRuntimeError("error in building jwt, empty values")
        try:
            decoded_header = _b64url_decode(self.header_original).decode("utf-8")
        except MIGTRuntimeError:
            decoded_header = ""
        # Java check_json_strings_equals compares parsed JSON semantics
        if _json_equals(self.header, decoded_header):
            res = self.header_original
        else:
            res = base64.b64encode(self.header.encode("utf-8")).decode("ascii")
        res += "." + base64.b64encode(self.payload.encode("utf-8")).decode("ascii")
        if self.signature:
            res += "." + self.signature
        return res

    def sections(self) -> dict[str, str]:
        """Sections usable by ``in: header|payload|signature`` checks."""
        return {
            "header": self.header,
            "payload": self.payload,
            "signature": self.signature,
        }


def _json_equals(a: str, b: str) -> bool:
    try:
        return json.loads(a) == json.loads(b)
    except json.JSONDecodeError:
        return a == b
