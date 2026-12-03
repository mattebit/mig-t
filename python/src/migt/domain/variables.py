"""Variables shared across operations inside a test run."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union

VarValue = Union[str, bytes, list]


@dataclass
class Var:
    """A named value saved during test execution (Java ``Var``).

    ``value`` may be a string, a list of strings, or raw message bytes.
    """

    name: str
    value: VarValue

    @property
    def type_name(self) -> str:
        if isinstance(self.value, bytes):
            return "message"
        if isinstance(self.value, list):
            return "string_array"
        return "string"

    def get_value_string(self) -> str:
        if isinstance(self.value, str):
            return self.value
        if isinstance(self.value, list):
            return str(self.value)
        raise KeyError(f'variable "{self.name}" holds a message, not a string')


class VariableNotFoundError(Exception):
    pass


def get_variable_by_name(name: str, variables: list[Var]) -> Var:
    for var in variables:
        if var.name == name:
            return var
    raise VariableNotFoundError(f'variable "{name}" not defined')


def build_string_with_vars(variables: list[Var], template: str) -> str:
    """Substitute ``$name$`` placeholders (Java ``Tools.buildStringWithVars``)."""
    import re

    found: dict[str, str] = {}
    for match in re.finditer(r"\$[^\$]*\$", template):
        name = match.group(0).replace("$", "")
        found[name] = get_variable_by_name(name, variables).get_value_string()
    result = template
    for name, value in found.items():
        # replace literal occurrences; re.escape keeps the value as text
        result = result.replace(f"${name}$", value)
    return result
