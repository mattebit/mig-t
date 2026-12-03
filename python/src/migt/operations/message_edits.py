"""Message operations (Java ``MessageOperation`` + ``Tools.editMessage*``).

Actions: remove parameter / remove match word / edit / edit regex / add /
save / save match / generate_poc, applied to a section of an ``HttpExchange``.

Java behaviors preserved, including the bugs:

- ``edit_message_param`` (HEAD) also overwrites ``message.host`` with the new
  value (Java comment: "this should be set when the message is converted");
- body edits in ``edit_message`` replace ALL matches while
  ``edit_message_param`` replaces only the FIRST;
- ``add`` on the URL inserts the value after the first matched
  ``param=...``; when nothing matches Java writes an empty request line (bug
  kept, it only ever fires on malformed input);
- ``remove match word`` on the URL does NOT quote the pattern (HEAD/BODY do);
- ``save``/``save match`` print a warning and still save when the extracted
  value is empty.
"""

from __future__ import annotations

import re
from typing import Any

from migt.domain.variables import Var, VariableNotFoundError, get_variable_by_name
from migt.errors import MIGTRuntimeError
from migt.messages.http_message import HttpExchange

SECTIONS = ("head", "body", "url", "raw")

# Java Pattern.quote: \Q...\E around the literal
def _quote(text: str) -> str:
    return re.escape(text)


class MessageOperation:
    """Runtime message operation (mirrors Java ``MessageOperation``)."""

    def __init__(self, mop_json: dict[str, Any]):
        self.from_: str = ""
        self.what = ""
        self.to = ""
        self.action: str = ""
        self.save_as = ""
        self.use = ""
        self.type = "http"
        self.url_decode = True
        self.template = ""
        self.output_path = ""
        self.result = True
        self.applicable = False

        for key, value in mop_json.items():
            if key == "from":
                section = value if isinstance(value, str) else ""
                if section not in SECTIONS:
                    raise MIGTRuntimeError("message section not valid")
                self.from_ = section
            elif key == "remove parameter":
                self.what, self.action = value, "remove_parameter"
            elif key == "remove match word":
                self.what, self.action = value, "remove_match_word"
            elif key == "edit":
                self.what, self.action = value, "edit"
            elif key == "edit regex":
                self.what, self.action = value, "edit_regex"
            elif key == "in":
                self.to = value
            elif key == "add":
                self.what, self.action = value, "add"
            elif key == "this":
                self.to = value
            elif key == "save":
                self.what, self.action = value, "save"
            elif key == "save match":
                self.what, self.action = value, "save_match"
            elif key == "as":
                self.save_as = value
            elif key == "use":
                self.use = value
            elif key == "type":
                if value == "http":
                    self.type = "http"
                elif value == "generate_poc":
                    self.type = "generate_poc"
                else:
                    raise MIGTRuntimeError("invalid message Op Type")
            elif key == "template":
                self.template = value
            elif key == "output_path":
                self.output_path = value
            elif key == "url decode":
                # Java getBoolean coerces "true"/"false" strings
                if isinstance(value, bool):
                    self.url_decode = value
                elif value == "true":
                    self.url_decode = True
                elif value == "false":
                    self.url_decode = False
                else:
                    raise MIGTRuntimeError(f"invalid boolean for 'url decode': {value!r}")
            else:
                raise MIGTRuntimeError(f'Message operation key " {key}" not valid')

    # Java MessageOperation.getAdding
    def _adding(self, vars: list[Var]) -> str:
        if self.use:
            try:
                return get_variable_by_name(self.use, vars).get_value_string()
            except (VariableNotFoundError, KeyError) as exc:
                # Java: ParsingException -> applicable stays false
                raise MIGTRuntimeError(str(exc)) from exc
        return self.to

    def execute(self, api: Any, vars: list[Var]) -> None:
        """Java ``MessageOperation.execute``: mutates ``api.message``."""
        try:
            if self.type == "generate_poc":
                self._generate_poc(api)
            else:
                if not self.action:
                    raise MIGTRuntimeError("Invalid action in message operation")
                self._execute_http(api, vars)
            self.applicable = True
        except MIGTRuntimeError:
            # Java: ParsingException -> applicable stays false
            pass

    # --- generate_poc -------------------------------------------------------

    def _generate_poc(self, api: Any) -> None:
        if not api.is_request:
            raise MIGTRuntimeError("Invalid POC generation, message should be a request")
        if self.template != "csrf":
            return  # Java: "CSRF template not supported", no error
        poc = generate_csrf_poc(api.message)
        if not self.output_path:
            raise MIGTRuntimeError("Invalid POC generation output path")
        try:
            with open(self.output_path, "w", encoding="utf-8") as handle:
                handle.write(poc)
        except OSError as exc:
            raise MIGTRuntimeError(
                f"Something went wrong while writing output file for POC generator: "
                f"{self.output_path} {exc}"
            ) from exc

    # --- http actions ---------------------------------------------------------

    def _execute_http(self, api: Any, vars: list[Var]) -> None:
        message: HttpExchange = api.message
        is_request: bool = api.is_request

        if self.action == "remove_parameter":
            self._remove_parameter(message, is_request)
        elif self.action == "add":
            self._add(message, is_request, vars)
        elif self.action == "edit":
            new_value = self._adding(vars)
            raw = edit_message_param(
                self.what, self.from_, message, is_request, new_value, is_body_regex=True,
            )
            self._set_message(message, raw)
        elif self.action == "edit_regex":
            new_value = self._adding(vars)
            raw = edit_message(self.what, self.from_, message, is_request, new_value)
            self._set_message(message, raw)
        elif self.action == "remove_match_word":
            self._remove_match_word(message, is_request)
        elif self.action in ("save", "save_match"):
            self._save(message, is_request, vars)

    def _set_message(self, message: HttpExchange, raw: bytes) -> None:
        # Java checks message.isRequest (the exchange flag), not the op's
        if message.is_request:
            message.request = raw
        else:
            message.response = raw

    def _remove_parameter(self, message: HttpExchange, is_request: bool) -> None:
        if self.from_ == "url":
            if not is_request:
                raise MIGTRuntimeError("Searching URL in response")
            url_header = message.get_url_header()
            new_url = re.sub(rf"&?{_quote(self.what)}=[^& ]*((?=&)|(?= ))", "", url_header, count=1)
            message.set_url_header(new_url)
        elif self.from_ == "head":
            message.remove_head_parameter(is_request, self.what)
        elif self.from_ == "body":
            body = message.get_body_str(is_request)
            message.set_body(is_request, re.sub(_quote(self.what), "", body))
        else:
            raise MIGTRuntimeError("invalid message section")

    def _add(self, message: HttpExchange, is_request: bool, vars: list[Var]) -> None:
        adding = self._adding(vars)
        if adding is None or adding == "":
            # Java TODO note: silently ignored
            return
        if self.from_ == "head":
            message.add_head_parameter(is_request, self.what, adding)
        elif self.from_ == "body":
            message.set_body(is_request, message.get_body_str(is_request) + adding)
        elif self.from_ == "url":
            if not is_request:
                raise MIGTRuntimeError("Searching URL in response")
            header_0 = message.get_url_header()
            pattern = rf"&?{_quote(self.what)}=[^& ]*((?=&)|(?= ))"
            match = re.search(pattern, header_0)
            if match:
                new_header = header_0[:match.end()] + adding + header_0[match.end():]
            else:
                # Java bug kept: when nothing matches the request line is emptied
                new_header = ""
            message.set_url_header(new_header)
        else:
            raise MIGTRuntimeError("invalid message section")

    def _remove_match_word(self, message: HttpExchange, is_request: bool) -> None:
        if self.from_ == "head":
            headers = message.get_headers(is_request)
            message.set_headers(
                is_request,
                [re.sub(_quote(self.what), "", header) for header in headers],
            )
        elif self.from_ == "body":
            body = message.get_body_str(is_request)
            message.set_body(is_request, re.sub(_quote(self.what), "", body))
        elif self.from_ == "url":
            if not is_request:
                raise MIGTRuntimeError("Searching URL in response")
            header_0 = message.get_url_header()
            # Java does not quote the pattern here
            message.set_url_header(re.sub(self.what, "", header_0, count=1))
        else:
            raise MIGTRuntimeError("invalid message section")

    def _save(self, message: HttpExchange, is_request: bool, vars: list[Var]) -> None:
        if self.from_ == "head":
            value = (
                message.get_head_param(is_request, self.what)
                if self.action == "save"
                else message.get_head_regex(is_request, self.what)
            )
            if value == "":
                print(f'Warning: saved head parameter "{self.what}" that has an empty value')
        elif self.from_ == "body":
            value = message.get_body_regex(is_request, self.what)
            if value == "":
                print(f'Warning: saved body regex "{self.what}" that matched an empty value')
        elif self.from_ == "url":
            if not is_request:
                raise MIGTRuntimeError("Trying to acces the url of a response message")
            value = (
                message.get_url_param(self.what, not self.url_decode)
                if self.action == "save"
                else message.get_url_regex(self.what)
            )
            if value == "":
                print(f'Warning: saved URL parameter "{self.what}" that has an empty value')
        else:
            raise MIGTRuntimeError("invalid message section")
        vars.append(Var(self.save_as, value))


# --- Tools.editMessage / editMessageParam ------------------------------------

def edit_message(
    regex: str,
    from_: str,
    message: HttpExchange,
    is_request: bool,
    new_value: str,
) -> bytes:
    """Java ``Tools.editMessage``: HEAD/BODY/URL regex replaceAll."""
    if from_ == "head":
        headers = message.get_headers(is_request)
        message.set_headers(
            is_request, [re.sub(regex, new_value, header) for header in headers]
        )
        return message.get_message(is_request)
    if from_ == "body":
        # replaceAll: every occurrence (edit_message_param uses replaceFirst)
        message.set_body(is_request, re.sub(regex, new_value, message.get_body_str(is_request)))
        return message.get_message(is_request)
    if from_ == "url":
        if not is_request:
            raise MIGTRuntimeError("Encoding URL in response")
        message.set_url_header(re.sub(regex, new_value, message.get_url_header()))
        return message.get_message(is_request)
    raise MIGTRuntimeError("invalid message section")


def edit_message_param(
    param_name: str,
    from_: str,
    message: HttpExchange,
    is_request: bool,
    new_value: str,
    is_body_regex: bool,
) -> bytes:
    """Java ``Tools.editMessageParam``."""
    if from_ == "head":
        message.edit_head_param(is_request, param_name, new_value)
        raw = message.get_message(is_request)
        message.host = new_value  # Java sets the host unconditionally here
        return raw
    if from_ == "body":
        if not is_body_regex:
            pattern = rf"(?<={_quote(param_name)}=)[^$\n& ]*"
        else:
            pattern = param_name
        new_body = re.sub(pattern, new_value, message.get_body_str(is_request), count=1)
        message.set_body(is_request, new_body)
        return message.get_message(is_request)
    if from_ == "url":
        if not is_request:
            raise MIGTRuntimeError("Encoding URL in response")
        url_header = message.get_url_header()
        new_url = re.sub(
            rf"{_quote(param_name)}=[^& ]*((?=&)|(?= ))",
            f"{param_name}={new_value}",
            url_header,
        )
        message.set_url_header(new_url)
        return message.get_message(is_request)
    raise MIGTRuntimeError("invalid message section")


# --- Tools.generate_CSRF_POC ---------------------------------------------------

_CSRF_TEMPLATE = """<!DOCTYPE html>
<html>
  <body>
    <h2>Attack Page</h2>
    <p>Service Provider (SP) is your service.</p>
    <p>Identity Provider (IdP) is the provider with which the SP allows to associate the account.</p>
    <p>These are the steps to reproduce the attack:</p>
    <p>1. The victim clicks on button to initiate force-login to IdP and victim logs in as the attacker because IdP suffering of Pre-Authentication Login CSRF. To simulate this step, the victim logs in with the attacker's IdP credentials.</p>
    <p>2. The victim logins at SP with victim credentials.</p>
    <p>3. The victim clicks on following link which suffers of CSRF, to associate attacker IdP account with the Victim SP account.</p>
    $INSERT_HERE$
    <br>
    <p>4. If the IdP attacker account has been associated with the victim SP account then the vulnerability has been properly exploited.</p>
  </body>
</html>"""

_POST_TEMPLATE = """  <form enctype="$ENCODING_TYPE$" method="$METHOD$" action="$URL$">
    <table>
        $BODY_PARAMETERS$
    </table>
    <input type="submit" value="Link vulnerable to CSRF account association with IdP">
  </form>
"""

_TEMPLATE_BODY_PARAMS = """       <tr>
        <td>$PARAM_NAME$</td>
        <td>
          <input type="text" value="$PARAM_VALUE$" name="$PARAM_NAME$">
        </td>
      </tr>"""


def generate_csrf_poc(message: HttpExchange) -> str:
    """Java ``Tools.generate_CSRF_POC``: CSRF form POC from the request."""

    def param_rows(params: dict[str, str]) -> str:
        out = ""
        for name, value in params.items():
            out += _TEMPLATE_BODY_PARAMS.replace("$PARAM_NAME$", name).replace(
                "$PARAM_VALUE$", value
            )
        return out

    encoding = message.get_head_param(True, "Content-Type").strip()
    body = message.get_body_str(True)
    url = message.request_url
    method = message.get_url_header().split(" ")[0]

    res = _POST_TEMPLATE
    res = res.replace("$ENCODING_TYPE$", encoding).replace("$METHOD$", method)

    if method == "POST":
        body_params: dict[str, str] = {}
        for match in re.finditer(r"([^=]*)=([^&\n$]*)(&|\n|$)", body):
            name, value = match.group(1), match.group(2)
            if name:
                body_params[name] = value if value else ""
        out_body_params = param_rows(body_params) if body else ""
        res = res.replace("$URL$", url).replace("$BODY_PARAMETERS$", out_body_params)
    else:
        has_query = "?" in url
        out_query_params = ""
        if has_query:
            raw_query = url.split("?", 1)[1]
            query_params: dict[str, str] = {}
            for match in re.finditer(r"([^=\n&]*)=([^=\n&]*)", raw_query):
                name, value = match.group(1), match.group(2)
                if name:
                    query_params[name] = value if value else ""
            out_query_params = param_rows(query_params)
        res = res.replace(
            "$URL$", url.split("?", 1)[0] if has_query else url
        ).replace("$BODY_PARAMETERS$", out_query_params)

    return _CSRF_TEMPLATE.replace("$INSERT_HERE$", res)
