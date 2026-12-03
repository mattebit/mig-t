"""Minimal JSONPath reader (subset of jayway JsonPath used by MIG-T).

Supported: ``$`` root, dot names (``$.a.b``), bracket names (``$['a']``),
array indices (``$.a[0]``), and the ``[*]`` wildcard (returns a list).
Anything else (``..``, filters, script expressions) raises ``NotImplementedError``.
Missing paths raise ``JSONPathNotFound`` (jayway ``PathNotFoundException``).
"""

from __future__ import annotations

import json
import re
from typing import Any


class JSONPathNotFound(Exception):
    pass


_TOKEN_RE = re.compile(r"\.\s*([A-Za-z0-9_\-]+)|\[\s*'([^']*)'\s*\]|\[\s*(\*|\d+)\s*\]")


def parse_path(path: str) -> list[tuple[str, Any]]:
    """Return a list of (kind, key) steps; kind in {name, index, wildcard}."""
    if not path.startswith("$"):
        # jayway also accepts paths without the root marker; treat them as relative
        path = "$" + (("." + path) if not path.startswith("[") else path)
    tokens: list[tuple[str, Any]] = []
    pos = 1
    while pos < len(path):
        match = _TOKEN_RE.match(path, pos)
        if match is None:
            rest = path[pos:pos + 8]
            raise NotImplementedError(f"unsupported JSONPath near {rest!r} in {path!r}")
        pos = match.end()
        if match.group(1) is not None:
            tokens.append(("name", match.group(1)))
        elif match.group(2) is not None:
            tokens.append(("name", match.group(2)))
        elif match.group(3) == "*":
            tokens.append(("wildcard", "*"))
        else:
            tokens.append(("index", int(match.group(3))))
    return tokens


def read_value(document: Any, path: str) -> Any:
    """Read ``path`` from a parsed JSON document (definite path → single value)."""
    steps = parse_path(path)
    current: Any = document
    for kind, key in steps:
        if current is None:
            raise JSONPathNotFound(f"path {path!r} not found (null at {kind}={key!r})")
        if kind == "name":
            if not isinstance(current, dict) or key not in current:
                raise JSONPathNotFound(f"path {path!r} not found (missing key {key!r})")
            current = current[key]
        elif kind == "index":
            if not isinstance(current, list) or key >= len(current):
                raise JSONPathNotFound(f"path {path!r} not found (bad index {key!r})")
            current = current[key]
        else:  # wildcard
            if not isinstance(current, list):
                raise JSONPathNotFound(f"path {path!r} not found (wildcard over non-list)")
            # jayway returns the full list for [*]
            current = list(current)
    return current


def read(json_text: str, path: str) -> Any:
    """Parse ``json_text`` and read ``path`` from it."""
    try:
        document = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise JSONPathNotFound(f"target content is not valid JSON: {exc}") from exc
    return read_value(document, path)


def evaluate_json_path(document: Any, path: str) -> Any:
    """Alias used by the engine: read a path from an already-parsed document."""
    return read_value(document, path)


def to_json_text(value: Any) -> str:
    """Render a matched object as compact JSON (Java JSONObject.toString)."""
    import json

    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
