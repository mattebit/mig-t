"""Runtime evaluation of MIG-T checks.

Faithful ports of Java ``Check.execute_http`` (URL/head/body sections),
``Check.execute_json`` (decoded JWT sections), ``Check.do_check`` and
``execute_regex``.

Python ``re`` rejects Java's variable-width lookbehind, so the param-extract
patterns are reimplemented with capture groups; the extracted values match
Java's observable behavior (documented in the migration plan §10.12).
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import unquote_plus

from migt.domain.variables import Var, get_variable_by_name
from migt.errors import MIGTRuntimeError
from migt.language.jsonpath import JSONPathNotFound, read as jsonpath_read, to_json_text
from migt.messages.http_message import HttpExchange

IS = "is"
IS_NOT = "is not"
CONTAINS = "contains"
NOT_CONTAINS = "not contains"
IS_PRESENT = "is present"
IS_NOT_PRESENT = "is not present"
IS_IN = "is in"
IS_NOT_IN = "is not in"
IS_SUBSET_OF = "is subset of"
MATCHES_REGEX = "matches regex"
NOT_MATCHES_REGEX = "not matches regex"
JSON_SCHEMA_COMPLIANT = "json schema compliant"


class Check:
    """Parsed, executable check (mirrors Java ``Check`` fields)."""

    def __init__(self, check_json: dict[str, Any]):
        self.in_: str = check_json.get("in", "")
        self.is_param_check = "check param" in check_json
        self.what: str = check_json.get("check param", check_json.get("check", ""))
        self.regex: str = check_json.get("check regex", "")
        self.op: str | None = None
        self.op_val = ""
        self.value_list: list[str] = []
        self.use_variable = bool(check_json.get("use variable", False))
        self.url_decode: bool = check_json.get("url decode", True)
        self.result = False
        self.applicable = False

        for key, op in (
            ("is", IS), ("is not", IS_NOT), ("contains", CONTAINS),
            ("not contains", NOT_CONTAINS), ("is in", IS_IN),
            ("is not in", IS_NOT_IN), ("is subset of", IS_SUBSET_OF),
            ("matches regex", MATCHES_REGEX), ("not matches regex", NOT_MATCHES_REGEX),
            ("json schema compliant", JSON_SCHEMA_COMPLIANT),
        ):
            if key in check_json:
                self.op = op
                value = check_json[key]
                if isinstance(value, list):
                    self.value_list = [str(v) for v in value]
                else:
                    self.op_val = str(value)
        if "is present" in check_json:
            present = check_json["is present"]
            text = present if isinstance(present, str) else ("true" if present else "false")
            self.op = IS_PRESENT if text == "true" else IS_NOT_PRESENT
            self.op_val = text

    # --- HTTP sections (Java execute_http) ---------------------------------

    def execute_http(self, message: HttpExchange, is_request: bool, vars: list[Var]) -> bool:
        if self.use_variable and self.op_val:
            self.op_val = get_variable_by_name(self.op_val, vars).get_value_string()

        if self.in_ == "url":
            if not is_request and not message.is_request:
                raise MIGTRuntimeError("Searching URL in response")
            msg_str = message.get_url_header()
        elif self.in_ == "body":
            msg_str = message.get_body_str(is_request)
        elif self.in_ == "head":
            msg_str = message.get_head_str(is_request)
        else:
            # JWT sections belong to execute_json (Java prints + returns false)
            raise MIGTRuntimeError(f'no valid "in" specified in check: "{self.in_}"')

        if msg_str == "":
            self.applicable = True
            return self.op == IS_NOT_PRESENT

        msg_str = self._url_decode(msg_str)

        if self.regex:
            return self._execute_regex(msg_str)

        if self.is_param_check:
            if self.in_ == "body":
                raise MIGTRuntimeError(
                    'Invalid check operation, cannot do "check param" over body, use "check regex" instead'
                )
            if self.in_ == "url":
                # Java: (?<=[?&]param=)[^\r\n&]* with a literal param
                m = re.search(r"[?&]" + re.escape(self.what) + r"=([^\r\n&]*)", msg_str)
                val = m.group(1) if m else ""
            else:
                # Java: (?<=param:\s?)[^\r\n]* — capture-group equivalent
                m = re.search(re.escape(self.what) + r":\s?([^\r\n]*)", msg_str)
                val = m.group(1).strip() if m else ""
            self.applicable = True
            return self._do_check(val)

        self.applicable = True
        if self.what not in msg_str:
            if self.op is not None:
                return self.op == IS_NOT_PRESENT
            return False
        if self.op is not None:
            return self.op != IS_NOT_PRESENT
        return True

    def _url_decode(self, string: str) -> str:
        # Java URLDecoder: '+' -> space; decode failures keep the original
        if self.url_decode:
            return unquote_plus(string, errors="replace")
        return string

    def _execute_regex(self, input: str) -> bool:
        m = re.search(self.regex, input)
        val = m.group(0) if m else ""
        self.applicable = True
        if self.op is None:
            return len(val) > 0
        return self._do_check(val)

    # --- decoded sections (Java execute_json) ------------------------------

    def execute_json(self, decoded: dict[str, str], vars: list[Var]) -> bool:
        if self.is_param_check:
            raise MIGTRuntimeError("Cannot execute a 'check param' in a json, please use 'check'")

        if self.in_ not in decoded:
            raise MIGTRuntimeError(f'no valid "in" specified in check: "{self.in_}"')
        j = decoded[self.in_]

        if self.regex:
            return self._execute_regex(j)

        if self.use_variable:
            var = get_variable_by_name(self.op_val, vars)
            value = getattr(var, "value", None)
            if isinstance(value, list):
                self.value_list = [str(v) for v in value]
            else:
                self.op_val = var.get_value_string()

        try:
            found_obj = jsonpath_read(j, self.what)
        except JSONPathNotFound:
            self.applicable = True
            return self.op == IS_NOT_PRESENT

        if self.op in (IS_PRESENT, IS_NOT_PRESENT):
            self.applicable = True
            return self.op == IS_PRESENT

        value_is_array = isinstance(found_obj, list)
        found_array = [str(x) for x in found_obj] if value_is_array else []
        found = None
        if not value_is_array:
            found = self._scalar_to_string(found_obj)

        self.applicable = True

        if self.op == IS:
            return found == self.op_val
        if self.op == IS_NOT:
            return found != self.op_val
        if self.op == CONTAINS:
            if not value_is_array:
                return self.op_val in (found or "")
            if self.value_list:
                return all(elem in found_array for elem in self.value_list)
            return self.op_val in found_array
        if self.op == NOT_CONTAINS:
            if not value_is_array:
                return self.op_val not in (found or "")
            if self.value_list:
                return all(elem not in found_array for elem in self.value_list)
            # Java quirk: the single-string case for NOT_CONTAINS over an array
            # returns found_array.contains(op_val) — reproduced faithfully
            return self.op_val in found_array
        if self.op == IS_PRESENT:
            return bool(found_array) if value_is_array else (found != "")
        if self.op == IS_NOT_PRESENT:
            return not found_array if value_is_array else (found == "")
        if self.op == IS_IN:
            return bool(self.value_list) and found in self.value_list
        if self.op == IS_NOT_IN:
            return not (bool(self.value_list) and found in self.value_list)
        if self.op == IS_SUBSET_OF:
            if not value_is_array:
                raise MIGTRuntimeError(
                    "Matched single element in jwt, but should be an array when using IS SUBSET OF"
                )
            return set(found_array).issubset(set(self.value_list))
        if self.op == MATCHES_REGEX:
            if value_is_array:
                raise MIGTRuntimeError("Check error: cannot execute a regex over a list")
            return re.search(self.op_val, found) is not None
        if self.op == NOT_MATCHES_REGEX:
            if value_is_array:
                raise MIGTRuntimeError("Check error: cannot execute a regex over a list")
            return re.search(self.op_val, found) is None
        if self.op == JSON_SCHEMA_COMPLIANT:
            raise NotImplementedError(
                "json schema compliant requires the jsonschema extra (planned later phase)"
            )
        raise MIGTRuntimeError(f"unsupported check operation: {self.op}")

    @staticmethod
    def _scalar_to_string(found_obj: Any) -> str:
        # Java handles str/number/dict; JSON booleans/null would crash Java,
        # here they render as their JSON text instead (documented deviation)
        if isinstance(found_obj, str):
            return found_obj
        if isinstance(found_obj, bool):
            return "true" if found_obj else "false"
        if isinstance(found_obj, (int, float)):
            return str(found_obj)
        if isinstance(found_obj, dict):
            return to_json_text(found_obj)
        if found_obj is None:
            return ""
        raise MIGTRuntimeError("invalid object resulting from JWT Path")

    # --- shared operator application (Java do_check) -----------------------

    def _do_check(self, val_to_check: str) -> bool:
        if self.op is None:
            return len(val_to_check) != 0
        if self.op == IS:
            return self.op_val == val_to_check
        if self.op == IS_NOT:
            return self.op_val != val_to_check
        if self.op == CONTAINS:
            return self.op_val in val_to_check
        if self.op == NOT_CONTAINS:
            return self.op_val not in val_to_check
        if self.op == IS_PRESENT:
            return val_to_check != ""
        if self.op == IS_NOT_PRESENT:
            return val_to_check == ""
        if self.op == IS_IN:
            return val_to_check in self.value_list
        if self.op == IS_NOT_IN:
            return val_to_check not in self.value_list
        if self.op == MATCHES_REGEX:
            return re.search(self.op_val, val_to_check) is not None
        if self.op == NOT_MATCHES_REGEX:
            return re.search(self.op_val, val_to_check) is None
        # Java: IS_SUBSET_OF / JSON_SCHEMA over HTTP sections are unsupported
        raise MIGTRuntimeError(f"Unsupported operand for Check in a message: {self.op}")


def execute_checks(checks: list[Any], message: HttpExchange, is_request: bool, vars: list[Var]) -> bool:
    """Java ``Tools.executeChecks`` over a message (message-type matching).

    ``checks`` entries are raw JSON dicts at this stage; Java catches nothing
    here, but ``matches_msg_type`` wraps this call in a try/except.
    """
    for item in checks:
        check = item if isinstance(item, Check) else Check(item)
        if not check.execute_http(message, is_request, vars):
            return False
    return True


def parse_checks(checks_array: list[Any]) -> list[Check]:
    result: list[Check] = []
    for item in checks_array:
        if not isinstance(item, dict):
            raise MIGTRuntimeError("check must be a JSON object")
        result.append(Check(item))
    return result
