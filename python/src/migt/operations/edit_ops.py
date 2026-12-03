"""Edit operations (Java ``EditOperation`` + ``Tools.editJson``).

Two execution contexts, like Java:

- against an HTTP message (``Operation_API``): URL/HEAD/BODY actions
  (remove / edit / edit regex / add / encode);
- inside a decode operation (``DecodeOperation_API``): plain-text (``txt``)
  edits and JWT-section JSON edits. XML/SAML editing needs the SAML library
  and arrives with a later phase (``NotImplementedError``).

Java behaviors preserved: URL edits pick the LAST matching occurrence (no
``break`` in the Java loop); ``jwt add`` with an empty value stores JSON
``null``; ``editJson`` keeps the original content untouched for ``save`` (only
non-save actions re-serialize the document).
"""

from __future__ import annotations

import json
import re
from typing import Any

from migt.domain.variables import Var, get_variable_by_name
from migt.errors import MIGTRuntimeError
from migt.language.jsonpath import JSONPathNotFound, evaluate_json_path
from migt.messages.http_message import HttpExchange

_JWT_SECTIONS = ("jwt header", "jwt payload", "jwt signature")

# Java's Jayway PutAction with a null value; keys are inserted at the root.
def edit_json(
    action: str,
    content: str,
    json_path: str,
    vars: list[Var],
    save_as: str,
    new_value: str,
    new_key: str = "",
) -> str:
    """Port of ``Tools.editJson``: remove / edit / add / save at a JSON path."""
    if action == "save":
        try:
            to_save = evaluate_json_path(json.loads(content), json_path)
        except (JSONPathNotFound, json.JSONDecodeError) as exc:
            raise JSONPathNotFound(str(exc)) from exc
        if isinstance(to_save, str):
            value: Any = to_save
        elif isinstance(to_save, bool):
            value = str(to_save)  # jayway yields Boolean; Java has no branch for it
        elif isinstance(to_save, (int, float)):
            value = str(to_save)
        elif isinstance(to_save, list):
            value = to_save
        else:
            raise MIGTRuntimeError("Invalid type of saving variable")
        vars.append(Var(save_as, value))
        return content  # Java returns the original content for SAVE

    try:
        document = json.loads(content)
    except json.JSONDecodeError as exc:
        raise JSONPathNotFound(str(exc)) from exc

    if action == "remove":
        parent, key = _split_path(document, json_path)
        if isinstance(parent, dict):
            if key not in parent:  # jayway delete raises PathNotFound
                raise JSONPathNotFound(f"path {json_path!r} not found")
            parent.pop(key)
        elif isinstance(parent, list) and isinstance(key, int) and 0 <= key < len(parent):
            parent.pop(key)
        else:
            raise JSONPathNotFound(f"cannot delete path {json_path!r}")
    elif action == "edit":
        parent, key = _split_path(document, json_path)
        if isinstance(parent, dict) and key not in parent:
            # jayway set() on a missing leaf raises PathNotFound
            raise JSONPathNotFound(f"path {json_path!r} not found")
        try:
            parent[key] = new_value
        except (TypeError, KeyError, IndexError) as exc:
            raise JSONPathNotFound(f"cannot set path {json_path!r}") from exc
    elif action == "add":
        # jayway put(): newKey is added INSIDE the object found at the path;
        # empty value becomes JSON null
        target = _resolve_path(document, json_path)
        if not isinstance(target, dict):
            raise JSONPathNotFound(f"path {json_path!r} not found (not an object)")
        target[new_key] = new_value if new_value != "" else None
    else:
        raise MIGTRuntimeError(f"invalid jwt action: {action}")
    return json.dumps(document, separators=(",", ":"))


def _resolve_path(document: Any, path: str) -> Any:
    """Resolve the object AT ``path`` (jayway read)."""
    from migt.language.jsonpath import parse_path

    steps = parse_path(path)
    current = document
    for kind, key in steps:
        if current is None:
            raise JSONPathNotFound(f"path {path!r} not found")
        try:
            current = current[key]
        except (TypeError, KeyError, IndexError) as exc:
            raise JSONPathNotFound(f"path {path!r} not found: {exc}") from exc
    return current


def _split_path(document: Any, path: str) -> tuple[Any, Any]:
    """Resolve the parent of ``path`` and its final key (our jayway subset)."""
    from migt.language.jsonpath import parse_path

    steps = parse_path(path)
    if not steps:
        raise JSONPathNotFound(f"empty path {path!r}")
    current = document
    for kind, key in steps[:-1]:
        if current is None:
            raise JSONPathNotFound(f"path {path!r} not found")
        try:
            current = current[key]
        except (TypeError, KeyError, IndexError) as exc:
            raise JSONPathNotFound(f"path {path!r} not found: {exc}") from exc
    kind, key = steps[-1]
    if current is None:
        raise JSONPathNotFound(f"path {path!r} not found")
    if kind == "name":
        if not isinstance(current, dict):
            raise JSONPathNotFound(f"path {path!r} not found (parent not an object)")
        return current, key
    # index: jayway delete/set cannot grow arrays
    if isinstance(current, list) and 0 <= key < len(current):
        return current, key
    raise JSONPathNotFound(f"path {path!r} not found (bad index)")


class EditOperation:
    """Runtime edit operation (mirrors Java ``EditOperation``)."""

    def __init__(self, eop_json: dict[str, Any]):
        self.use = ""
        self.save_as = ""
        self.value = ""
        self.xml_action = ""
        self.xml_action_name = ""
        self.xml_tag = ""
        self.xml_attr = ""
        self.xml_occurrency: int | None = None
        self.self_sign = False
        self.remove_signature = False
        self.sign = False
        self.jwt_private_key_pem = ""
        self.what = ""
        self.key_add = ""
        self.txt_action = ""
        self.txt_action_name = ""
        self.encodings: list[str] = []
        self.action = ""
        self.from_: str = ""
        self.result = True
        self.applicable = False

        for key, value in eop_json.items():
            if key == "use":
                self.use = value
            elif key == "as":
                self.save_as = value
            elif key == "value":
                self.value = value
            elif key in (
                "add tag", "add attribute", "edit tag", "edit attribute",
                "remove tag", "remove attribute", "save tag", "save attribute",
            ):
                self.xml_action = key
                self.xml_action_name = value
            elif key == "self-sign":
                self.self_sign = bool(value)
            elif key == "remove signature":
                self.remove_signature = bool(value)
            elif key == "xml tag":
                self.xml_tag = value
            elif key == "xml occurrency":
                self.xml_occurrency = int(value)
            elif key == "xml attribute":
                self.xml_attr = value
            elif key == "jwt from":
                section = value if isinstance(value, str) else ""
                if section not in ("header", "payload", "signature"):
                    raise MIGTRuntimeError("Invalid jwt section")
                self.jwt_section = section
            elif key in ("jwt remove", "jwt edit", "jwt add", "jwt save"):
                self.action = key.replace("jwt ", "jwt:")
                self.what = value
            elif key == "jwt sign":
                self.sign = True
                self.jwt_private_key_pem = value
            elif key in ("txt remove", "txt edit", "txt add", "txt save"):
                self.txt_action = key.replace("txt ", "")
                self.txt_action_name = value
            elif key == "encodings":
                if not isinstance(value, list):
                    raise MIGTRuntimeError("encodings must be an array")
                self.encodings = list(value)
            elif key == "encode":
                self.action = "encode"
                self.what = value
            elif key == "from":
                section = value if isinstance(value, str) else ""
                if section not in ("head", "body", "url", "raw"):
                    raise MIGTRuntimeError("message section not valid")
                self.from_ = section
            elif key == "edit":
                self.action = "edit"
                self.what = value
            elif key == "edit regex":
                self.action = "edit_regex"
                self.what = value
            elif key == "add":
                self.action = "add"
                self.what = value
            elif key == "remove":
                self.action = "remove_parameter"
                self.what = value
            elif key == "key":
                self.key_add = value
            else:
                raise MIGTRuntimeError(f'Invalid key "{key}" in Edit Operation')

        if self.action == "encode" and not self.encodings:
            raise MIGTRuntimeError("Using encode in Edit Operation, but not providing encodings")

    def _encode(self, encodings: list[str], value: str) -> str:
        # lazy import: decode.py imports this module for EditOperation
        from migt.operations.decode import encode

        return encode(encodings, value)

    def execute(self, api: Any, vars: list[Var]) -> None:
        """Java ``EditOperation.execute``: resolves ``use`` then dispatches."""
        if self.use:
            self.value = get_variable_by_name(self.use, vars).get_value_string()

        from migt.operations.decode import DecodeAPI

        if isinstance(api, DecodeAPI):
            self._execute_decode_api(api, vars)
        else:
            self._execute_operation_api(api)

    # --- HTTP message mode -----------------------------------------------------
    def _execute_operation_api(self, api: Any) -> None:
        message: HttpExchange = api.message
        is_request: bool = api.is_request

        if self.from_ == "url":
            if not is_request:
                raise MIGTRuntimeError("trying to access the URL of a response message")
            if self.action == "remove_parameter":
                message.remove_url_param(self.what)
            elif self.action == "remove_match_word":
                pass  # Java: TODO no-op
            elif self.action == "edit":
                message.edit_url_param(self.what, self.value)
            elif self.action == "edit_regex":
                message.edit_url_regex(self.what, self.value)
            elif self.action == "add":
                message.add_url_param(self.what, self.value)
            elif self.action == "encode":
                old_value = message.get_url_param(self.what)
                message.edit_url_param(self.what, self._encode(self.encodings, old_value))
            else:
                raise MIGTRuntimeError("invalid edit operation action")
        elif self.from_ == "head":
            if self.action == "remove_parameter":
                message.remove_head_parameter(is_request, self.what)
            elif self.action == "remove_match_word":
                pass  # Java: TODO no-op
            elif self.action == "edit":
                message.edit_head_param(is_request, self.what, self.value)
            elif self.action == "edit_regex":
                message.edit_head_regex(is_request, self.what, self.value)
            elif self.action == "add":
                message.add_head_parameter(is_request, self.what, self.value)
            elif self.action == "encode":
                old_value = message.get_head_param(is_request, self.what)
                message.edit_head_param(
                    is_request, self.what, self._encode(self.encodings, old_value)
                )
            else:
                raise MIGTRuntimeError("invalid edit operation action")
        elif self.from_ == "body":
            if self.action == "edit_regex":
                message.edit_body_regex(is_request, self.what, self.value)
            elif self.action == "add":
                message.add_body(is_request, self.value)
            elif self.action == "encode":
                old_value = message.get_body_regex(is_request, self.what)
                message.edit_body_regex(
                    is_request, self.what, self._encode(self.encodings, old_value)
                )
            else:
                # Java: remove/edit are TODO no-ops on body
                pass
        elif self.from_ == "raw":
            # Java: all RAW actions are TODO no-ops
            pass
        else:
            # Java: switch on a null section throws -> caught -> not applicable
            raise MIGTRuntimeError("missing 'from' section in Edit Operation")

        self.applicable = True

    # --- decode-operation mode ---------------------------------------------------

    def _execute_decode_api(self, api: Any, vars: list[Var]) -> None:
        if api.type == "jwt":
            self._execute_jwt(api, vars)
        else:
            self._execute_txt(api, vars)

    def _execute_jwt(self, api: Any, vars: list[Var]) -> None:
        section = getattr(self, "jwt_section", "")
        if not section:
            if self.sign:
                # JWT re-signing needs the crypto extra; arrives later
                raise NotImplementedError("jwt sign requires the crypto extra (planned later phase)")
            raise MIGTRuntimeError("missing jwt section in Edit operation")

        jwt = api.jwt
        current = {"header": jwt.header, "payload": jwt.payload, "signature": jwt.signature}[section]
        try:
            updated = edit_json(self.action.removeprefix("jwt:"), current, self.what,
                                vars, self.save_as, self.value, self.key_add)
        except JSONPathNotFound:
            # Java: applicable=false, result=false
            self.applicable = False
            self.result = False
            return
        setattr(jwt, section, updated)
        self.applicable = True  # Java sets this inside the JWT branch

    def _execute_txt(self, api: Any, vars: list[Var]) -> None:
        if not self.txt_action:
            raise MIGTRuntimeError("txt action not specified")
        text = api.txt
        pattern = re.escape(self.txt_action_name)
        if self.txt_action == "remove":
            api.txt = re.sub(pattern, "", text)
        elif self.txt_action == "edit":
            api.txt = re.sub(pattern, self.value, text)
        elif self.txt_action == "add":
            match = re.search(pattern, text)
            if match:
                api.txt = text[:match.end()] + self.value + text[match.end():]
        elif self.txt_action == "save":
            match = re.search(pattern, text)
            vars.append(Var(self.save_as, match.group(0) if match else ""))
        self.applicable = True  # Java sets this at the end of the NONE branch
