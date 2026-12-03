"""Keyword tables for the MIG-T language.

Values mirror the Java implementation in ``tool/src/main/java/migt``:

- ``Check.CheckIn.fromString`` -> CHECK_IN_VALUES
- ``Check.CheckOps`` -> CHECK_OP_KEYS
- ``Check`` ctor switch -> CHECK_KEYS
- ``DecodeOperation.*.fromString`` and ctor switch -> DECODE_*
- ``Operation`` ctor -> OPERATION_ACTIVE_KEYS / OPERATION_KEYS
- ``Test`` ctor -> TEST_KEYS / TEST_REQUIRED_KEYS / TEST_TYPES
"""

from __future__ import annotations

CHECK_IN_VALUES = frozenset({"head", "body", "url", "header", "payload", "signature"})

CHECK_OP_KEYS = frozenset(
    {
        "is",
        "is not",
        "contains",
        "not contains",
        "is present",
        "is in",
        "is not in",
        "is subset of",
        "matches regex",
        "not matches regex",
        "json schema compliant",
    }
)

CHECK_KEYS = CHECK_OP_KEYS | {"in", "check param", "check", "check regex", "use variable", "url decode"}

# The op value for these keys may be either a string or an array of strings.
_CHECK_STRING_OR_LIST_OPS = frozenset({"contains", "not contains", "is in", "is not in", "is subset of"})

DECODE_FROM_VALUES = frozenset({"head", "body", "url", "jwt header", "jwt payload", "jwt signature"})
DECODE_ENCODING_VALUES = frozenset({"base64", "url", "deflate"})
DECODE_TYPE_VALUES = frozenset({"jwt", "xml"})
DECODE_KEYS = frozenset(
    {
        "type",
        "decode param",
        "decode regex",
        "encodings",
        "from",
        "decode operations",
        "checks",
        "edits",
        "jwt check sig",
        "jwe decrypt",
        "jwe encrypt",
    }
)

OPERATION_KEYS = frozenset(
    {
        "message type",
        "checks",
        "decode operations",
        "message operations",
        "edit operations",
        "session operations",
        "preconditions",
        "action",
        "then",
        "session",
        "from session",
        "to session",
        "save",
        "replace request",
        "replace response",
        "at_hash_verify",
        "at_hash_update",
    }
)

# Keys that only the active-test branch of the Java Operation constructor reads;
# in passive tests they are silently ignored (matching Java).
OPERATION_ACTIVE_KEYS = frozenset(
    {
        "action",
        "then",
        "session",
        "from session",
        "to session",
        "save",
        "replace request",
        "replace response",
        "preconditions",
    }
)

OPERATION_LIST_KEYS = frozenset(
    {
        "checks",
        "decode operations",
        "message operations",
        "edit operations",
        "session operations",
        "preconditions",
    }
)

OPERATION_ACTION_VALUES = frozenset({"intercept"})
OPERATION_THEN_VALUES = frozenset({"forward", "drop"})

TEST_KEYS = frozenset(
    {
        "name",
        "type",
        "description",
        "position",
        "result",
        "operations",
        "sessions",
        "references",
        "violated_properties",
        "mitigations",
        "affected_entity",
    }
)

TEST_REQUIRED_KEYS = frozenset({"name", "type", "sessions"})
TEST_TYPES = frozenset({"passive", "active"})

TEST_RESULT_PREFIXES = ("correct flow", "incorrect flow", "assert_only")

SUITE_KEYS = frozenset({"test suite", "tests"})
SUITE_META_KEYS = frozenset({"name", "description", "filter messages"})

MSG_DEF_KEYS = frozenset({"name", "is request", "response name", "request name", "checks"})
