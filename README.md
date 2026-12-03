# MIG-T (Python)

Python implementation of the MIG-T OIDC/OAuth2 pentesting tool: a test
language for passive and active web/API tests, executed over captured HTTP
exchanges. The Java/Burp version was removed after the migration completed;
its history remains in git (`mig-headless` branch and earlier commits).

- Tool: [`python/`](python/README.md) — parser, passive/active engines,
  mitmproxy addon, HTTP API + web UI, CLI (`migt validate|run|proxy|api`).
- Test corpora: `testdata/` (API/demo corpus) and `testdata/headless/`
  (headless fixture corpus). `msg_def.json` and the test-suite JSON format
  are unchanged from the Java tool.
- [`templates/msg_def_template.json`](templates/msg_def_template.json) —
  message-definition template.
- [`docs/MIGRATION_GUIDE.md`](docs/MIGRATION_GUIDE.md) — guide for existing
  MIG-T users (installing, behavioral deltas, Burp→mitmproxy, CA bootstrap).
- [`docs/feature_matrix.md`](docs/feature_matrix.md) — keyword tables and the
  Java→Python mapping.

## Quick start

```bash
PYTHONPATH=python/src python -m migt run \
  --msg-def testdata/headless/msg_def.json \
  --openid-federation testdata/headless/openid-federation \
  testdata/headless/tests
```

Tests: `cd python && python -m pytest`.

## Use cases

Each use case below is runnable as shown (examples assume the repo root and
`PYTHONPATH=python/src`).

### 1. Compliance / regression testing of OIDC Federation endpoints

Run the bundled corpora against a live entity configuration or trust-chain
response — no proxy, no network from the tool: you feed the bytes, it judges.

```bash
curl -s https://rp.example.org/.well-known/openid-federation > ec.jwt
python -m migt run \
  --msg-def testdata/msg_def.json \
  --openid-federation ec.jwt \
  testdata/tests/OIDC_FEDERATION_1.1/Intermediate/EC
# → [test_presence.json] Entity configuration JWT alg is not none: PASSED ...
# exit 0/1 → drop into CI or a cron health check
```

### 2. Active security testing of OIDC flows (Burp replacement)

Intercept live OIDC traffic through mitmproxy; each message is matched by
type and the test's operations are applied on the wire: parameter
replacement, nested JWT decoding, `at_hash` verification, response dropping,
cross-message variable comparisons.

```bash
python -m migt proxy \
  --msg-def testdata/msg_def.json \
  --session-ports '{"s1": 8081}' my_suites/*.json
# point the browser through 127.0.0.1:8081 (trust the mitmproxy CA first);
# e.g. a test checks that the "state" echoed in the redirect equals the one sent
```

### 3. End-to-end browser flows with session tracks

When the flow must be *driven* (login, consent, logout), tests declare
browser tracks that a Playwright-backed driver executes through the proxy:

```text
open | https://rp.example.org/login |
type | id=id_username | user
type | id=id_password | ***
click | id=agree |
```

```bash
python -m playwright install      # browser extra, once
python -m migt proxy --config python/examples/config.toml my_track_suite.json
```

The SPID/CIE testplan ecosystem models exactly this: 8 sessions simulating
login, SSO, logout, wrong credentials.

### 4. Test-plan authoring and validation

Author or generate suite JSON, then validate it before distributing — all
errors in one pass, or interactively in the web UI's validator panel:

```bash
python -m migt validate --msg-def testdata/msg_def.json my_suite.json
# → every validation error with its JSON path; exit 0/1
```

### 5. CI-style health gate over the HTTP API

The API (replacement of the old Spring demo) accepts a captured response and
returns the Java-compatible verdict — usable from a pipeline or a browser:

```bash
python -m migt api --testdata testdata --port 8000
curl -X POST http://localhost:8000/api/tests/run \
  -d '{"path": "OIDC_FEDERATION_1.1/Intermediate/EC/ALL-ALL-alg-entity configuration-body.header-presence.json", "capture": {"url": "https://rp.example.org/.well-known/openid-federation", "status": 200, "body": "<JWT>", ...}}'
# → {"result": "1/1 test passati", "tests": [{"testName": ..., "message": "PASSED"}]}
```

`GET /` serves a small web UI for the same flows (suite browser, runner,
validator).

### 6. Capture triage / analysis

Point the engine at a file of captured exchanges and get machine-readable
verdicts for every suite — engagement wrap-ups, regression tracking:

```bash
python -m migt run --msg-def testdata/msg_def.json \
  --messages captures.json --json --output results/ my_suites/
```

### 7. Generic HTTP-based protocol testing

The engine is protocol-agnostic: a new target means authoring a new
`msg_def.json` + suites, not code. Minimal HTTP hardening checks:

```json
{"in": "head", "check param": "Strict-Transport-Security", "is present": "true"}
{"in": "head", "check param": "Set-Cookie", "contains": "HttpOnly"}
{"in": "body", "check": "$.error_description", "matches regex": "(?i)sql|exception"}
```

Note the boundaries: the tool executes declarative, pre-written tests (no
crawling or fuzzing), and message recognition is name-based from
`msg_def.json`.

License: Apache-2.0 (see [`LICENCE`](LICENCE)).
