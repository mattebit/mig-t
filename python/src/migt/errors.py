"""Error types for the MIG-T Python engine."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class MIGTParseError:
    """A single parse/validation error with source location context.

    ``path`` is the JSON path inside the document (e.g. ``tests[0].test.operations[2]``),
    ``source`` is the file the document was read from.
    """

    message: str
    path: str = ""
    source: str = ""

    def __str__(self) -> str:
        location = self.source or "<input>"
        if self.path:
            return f"{location}: {self.path}: {self.message}"
        return f"{location}: {self.message}"


class MIGTRuntimeError(Exception):
    """Runtime error during test execution (Java ``ParsingException``/RuntimeException)."""


@dataclass
class ErrorCollector:
    """Accumulates parse errors so a validation run reports all of them."""

    errors: list[MIGTParseError] = field(default_factory=list)

    def add(self, message: str, path: str = "", source: str = "") -> None:
        self.errors.append(MIGTParseError(message, path=path, source=source))

    def extend(self, other: "ErrorCollector", prefix: str = "") -> None:
        for err in other.errors:
            path = f"{prefix}{err.path}" if prefix else err.path
            self.errors.append(MIGTParseError(err.message, path=path, source=err.source))

    @property
    def ok(self) -> bool:
        return not self.errors

    def format_all(self) -> str:
        return "\n".join(str(e) for e in self.errors)
