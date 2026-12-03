"""at_hash verification (Java ``At_Hash_check``).

Pure stdlib: SHA-256/384/512 over the access token, first 128 bits,
base64url-encoded, compared with the ``at_hash`` claim of the ``id_token``
in the response body. ``at_hash_update`` (Java ``At_Hash_update``) needs
JWT re-signing, so it stays ``NotImplementedError`` until the crypto phase.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from migt.errors import MIGTRuntimeError
from migt.operations.jwt_model import JWT

_HASHES = {"S256": hashlib.sha256, "S384": hashlib.sha384, "S512": hashlib.sha512}


def generate_at_hash(access_token: str, alg: str) -> str:
    """Java algorithm: hash(access_token), first 16 bytes, base64url."""
    factory = _HASHES.get(alg[1:] if alg else "")
    if factory is None:
        raise MIGTRuntimeError(f"At_Hash module: unsupported hashing alg: {alg}")
    hashed = factory(access_token.encode("utf-8")).digest()
    left = hashed[:16]
    # Java base64url (URL-safe alphabet, no padding)
    return base64.urlsafe_b64encode(left).decode("ascii").rstrip("=")


class AtHashCheck:
    """Module verifying ``at_hash`` (Java ``At_Hash_check``)."""

    def __init__(self) -> None:
        self.result = True
        self.applicable = False

    def execute(self, api: Any) -> None:
        if api.is_request:
            raise MIGTRuntimeError("Expecting a response got request in At_Hash module")

        body = api.message.get_body_str(False)
        try:
            doc = json.loads(body)
            id_token = doc["id_token"]
            access_token = doc["access_token"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            # Java RuntimeException -> caught by Operation -> not applicable
            raise MIGTRuntimeError("Invalid JSON in body") from exc

        try:
            jwt = JWT()
            jwt.parse(id_token)
            alg = json.loads(jwt.header)["alg"]
            at_hash = json.loads(jwt.payload)["at_hash"]
        except (MIGTRuntimeError, json.JSONDecodeError, KeyError) as exc:
            # Java prints and sets result=false (still applicable=false until
            # the end: Java leaves applicable false here)
            print(exc)
            self.result = False
            return

        try:
            generated = generate_at_hash(access_token, alg)
        except MIGTRuntimeError as exc:
            # Java prints "unsupported hashing alg" and sets result=false
            print(exc)
            self.result = False
            return

        self.result = generated == at_hash
        self.applicable = True
