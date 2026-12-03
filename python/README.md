# migt (Python)

Python migration of the MIG-T pentesting tool. The parser and domain engine
are stdlib-only; adapters (mitmproxy, FastAPI, browser) are optional extras.
See [`docs/feature_matrix.md`](../docs/feature_matrix.md) for the keyword
tables and Java→Python mapping, and [`docs/MIGRATION_GUIDE.md`](../docs/MIGRATION_GUIDE.md)
for the user-facing guide (installing, existing test JSON, Burp→mitmproxy CA
bootstrap).

## Run without installing (no network required)

```bash
PYTHONPATH=python/src python -m migt --version
```

Validate definitions and suites (all errors reported, exit 0/1):

```bash
PYTHONPATH=python/src python -m migt validate \
  --msg-def testdata/headless/msg_def.json \
  testdata/headless/tests/test_presence.json
```

Execute suites passively — the `--openid-federation` flag reproduces the Java
headless wrapper's synthetic exchange (`headless/src/main/java/demo/App.java`):

```bash
PYTHONPATH=python/src python -m migt run \
  --msg-def testdata/headless/msg_def.json \
  --openid-federation testdata/headless/openid-federation \
  testdata/headless/tests/*.json
```

Or run against captured exchanges (`{"exchanges": [{"request": "...", "response": "..."}]}`,
values as text or `b64:<base64>`):

```bash
PYTHONPATH=python/src python -m migt run --msg-def msg_def.json --messages exchanges.json suite.json --json
```

### Headless conveniences

- Suite arguments may be **directories** — JSON files are discovered
  recursively (like the Java headless runner; `msg_def.json` is never treated
  as a suite).
- `--test NAME` (repeatable) runs only tests whose name matches exactly, or
  falls back to a substring match.
- `--output DIR_OR_JSON` writes machine-readable results
  (`DIR/results.json` by default).
- Exit codes are stable: `0` = all tests passed, `1` = failures or
  setup/validation errors. A final `SUMMARY:` line counts
  passed/failed/error outcomes.

## mitmproxy addon (requires the `proxy` extra)

`python/src/migt/proxy/addon.py` replaces the Burp extension with a
transport-only mitmproxy addon: it scopes every intercepted flow to a session
by listener port (port-per-session mode, like Java's `Session.port`), keeps
one capture record per flow, and runs the loaded passive suites against a
session's completed exchanges whenever a response is observed. The module
imports nothing from mitmproxy, so the engine works without it.

```bash
# once mitmproxy is installed (not available offline here)
pip install -e "python[proxy]"   # or: pip install mitmproxy
mitmdump -s python/src/migt/proxy/addon.py \
  --set migt_msg_def=testdata/headless/msg_def.json \
  --set migt_suites=testdata/headless/tests/test_presence.json \
  --set 'migt_session_ports={"s1": 8081}'
```

On first run mitmproxy generates its CA at `~/.mitmproxy/mitmproxy-ca-cert.pem`;
trust it in the intercepting client (browser import, OS trust store, or
`curl --cacert`) — see [`docs/MIGRATION_GUIDE.md`](../docs/MIGRATION_GUIDE.md)
for step-by-step bootstrap instructions.

Point the client (browser for session `s1`) at listener port 8081; flows that
arrive on an unknown port are recorded as unscoped and never modified.
Results are logged by the addon and kept in `addon.outcomes`.

`migt proxy` wraps the mitmdump invocation above (same flags plus
`--config CONFIG.toml` with `msg_def`, `suites`, `session_ports`,
`listen_host`, `listen_port` keys):

```bash
PYTHONPATH=python/src python -m migt proxy \
  --msg-def testdata/headless/msg_def.json \
  --session-ports '{"s1": 8081}' \
  testdata/headless/tests/*.json
```

Active tests are supported without a browser: `addon.enable_active()` turns
on interception. A test executor submits each operation through
`migt.proxy.coordinator.ActiveCoordinator.submit(port, op, vars)` (the Java
`waiting`/`resume()` bridge, with a bounded timeout via
`--set migt_active_timeout=<seconds>`); the request/response hooks match the
intercepted flow against the pending operation's message type, execute its
modules (preconditions, replace request/response, message/edit/decode/checks,
`at_hash_verify`) and apply the decision — edited bytes are written back to
the flow, `then: drop` kills it.

## Browser/session tracks (Playwright adapter)

Session tracks are the Java `ExecuteTrack` port. The engine core is
browser-agnostic (`migt.browser.base` duck-typed protocol: `BrowserDriver`,
`Page`, `Element`); `migt.browser.playwright_adapter` provides the real
driver (requires `pip install -e "python[browser]"`), launched with an
HTTP(S) proxy on the session's listener port and certificate errors ignored.

```python
from migt.engine.active import execute_active_test
from migt.browser.playwright_adapter import make_driver_factory
from migt.sessions.model import Session

session = Session("s1", "8081")
session.set_track_from_string("open | https://rp.example/login |\nclick | id=go |")
outcome = execute_active_test(
    test, msg_types, coordinator, {"s1": 8081},
    driver_factory=make_driver_factory(headless=True),
    sessions={"s1": session},
)
```

Supported: `start`/`pause`/`resume`/`stop`/`clear cookies` session actions,
track actions (`open`, `click`, `type`, `wait`, `set var`, `clear cookies`,
`alert`, `snapshot`, `diff`, `equals`, the `assert *` family), session
operations (`save`/`insert`/`mark`/`remove` incl. `range` syntax), and the
active-test oracles (`correct flow [session]`, `incorrect flow [session]`,
`assert_only [session]` — the session named after `flow` decides the result,
all sessions do by default).

Known Java quirks preserved: the shared snapshot string, `diff` ending on
equality (and `equals` on difference), not-clickable/not-visible asserts
"succeeding" through the element-timeout path, and `ExecuteTrack` iterating
its original track after an edit while the resume index comes from the new
one.

## HTTP API (Spring demo replacement)

`python/src/migt/api/` replaces the Spring Boot demo API with the same two
endpoints over the Python engine:

```bash
# zero-dependency dev server (stdlib only, works offline)
PYTHONPATH=python/src python -m migt api \
  --testdata testdata --port 8000

# FastAPI deployment path (requires: pip install -e "python[api]")
PYTHONPATH=python/src python -m migt api \
  --testdata testdata --port 8000 --fastapi
```

- `GET /api/tests/selectprotocol` → test-data protocol folders
- `POST /api/tests/openidfederationbrowser` → runs the passive suites for the
  captured browser exchange (`{"url", "method", "status", "protocol", "type",
  "entityFederationType", "body", ...}`), with Java's placeholder
  substitutions, and returns `{"result": "<n>/<m> test passati",
  "tests": [{testName, description, applicable, type, message, positionJWT}]}`.

Both servers share `migt.api.service.ApiService`; the stdlib adapter is the
contract-tested one in this offline environment.

## Web UI (plan §10)

Serving the API also serves a small single-page UI at `GET /` — zero build
step, vanilla JS, works in the stdlib dev server:

```bash
PYTHONPATH=python/src python -m migt api --testdata testdata --port 8000
# then open http://127.0.0.1:8000/
```

Panels:

1. **Test suites** — browse the bundled corpora by protocol, view a suite's
   JSON (`GET /api/tests/suites`, `GET /api/tests/suite`).
2. **Runner** — execute the selected suite's passive tests against a browser
   capture (`POST /api/tests/run`, same Java `TestResultResponse` shape as the
   `openidfederationbrowser` route).
3. **Validator** — paste suite JSON and get the parser's full diagnostics
   (`POST /api/validate`; an improvement over Java, whose demo API never
   exposed them).

Suite paths are resolved relative to `testdata/tests` with traversal
refused. Not covered here (they need the proxy/browser extras): session-track
editor/runner and live recording controls — those stay behind the CLI and the
mitmproxy addon per the plan.

## Slice 1 scope

`migt validate` parses `msg_def.json` and test-suite JSON strictly and reports
all errors (exit code 0/1). Scope and deviations from Java behavior are
documented in the module docstrings (`migt/language/*`).

## Tests

```bash
cd python && python -m pytest
```
