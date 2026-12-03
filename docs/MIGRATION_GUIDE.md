# MIG-T migration guide (Java/Burp → Python)

This guide is for existing MIG-T users moving from the Java/Burp tool to the
Python implementation (`python/src/migt`). It covers what is shipped, how
existing test JSON behaves, and the proxy substitution.

**Status: prototype.** All engine phases are
implemented and tested (270 tests), but production hardening (Docker image,
SBOM, CI pipelines) is intentionally deferred — see
[Prototype limitations](#prototype-limitations).

## 1. What replaces what

| Java/Burp | Python |
|---|---|
| Swing GUI (run/driver selection) | `migt run` CLI, `migt validate`, or the web UI at `GET /` of the API server |
| Burp extension (`BurpExtender`) | mitmproxy addon (`migt/proxy/addon.py`), launched by `migt proxy` or `mitmdump -s` |
| Burp port-per-session listeners | `--session-ports '{"s1": 8081}'` (same semantics) |
| Spring demo API (`/api/tests/…`) | `migt.api` (stdlib or FastAPI server), same two routes + web UI |
| Java headless wrapper (`App.java`) | `migt run --openid-federation JWTFILE` |
| `ExecuteTrack` + Selenium/Playwright | `migt.engine.active` + Playwright adapter (`browser` extra) |

The demo API's two routes are replaced one-for-one:

- `GET /api/tests/selectprotocol` → same JSON list;
- `POST /api/tests/openidfederationbrowser` → same request/response shape
  (`{"result": "n/m test passati", "tests": [...]}`).

New routes serve the web UI: `GET /` (page), `GET /api/tests/suites`,
`GET /api/tests/suite`, `POST /api/tests/run`, `POST /api/validate`.

## 2. Installing and running

Zero dependencies for the core (parser + passive engine + CLI):

```bash
# without installing
PYTHONPATH=python/src python -m migt --version

# or properly
pip install ./python            # core
pip install "./python[proxy]"   # + mitmproxy
pip install "./python[api]"     # + FastAPI/uvicorn
pip install "./python[browser]" # + Playwright
```

Python 3.10–3.12.

## 3. Your existing test JSON: unchanged, with known deltas

`msg_def.json` and test-suite files keep the exact Java format. The parser is
a faithful port, with these deliberate differences (all documented in the
module docstrings):

1. **All errors reported.** `migt validate` lists every validation error in
   one pass; Java stopped at the first `ParsingException`.
2. **Unknown keys are handled exactly like Java.** Operation-level,
   decode-operation-level and suite-root keys the tool doesn't know are
   silently ignored, as in Java (the official mig SPID/CIE testplans emit
   such keys, e.g. op-level ``check``). Unknown keys *inside edit
   operations* are rejected, also as in Java (``EditOperation`` throws
   ``Invalid key`` there — two SPID corpus files hit this and fail in the
   Java tool as well).
3. **Matched messages are recorded.** Java's passive path never populated the
   match list, so the API always printed "nessun messaggio abbinato"; the
   Python engine reports real match counts (`matched=` in `migt run`).
4. **Extra keys next to a `test` entry are ignored**, matching Java.
5. Known Java quirks preserved on purpose (do not expect different results):
   the `{Sender}` placeholder is never substituted (upstream bug, still
   fails as in Java), `"is in"` with a plain string behaves like Java's
   single-string coercion, and `getBoolean`-style `"true"`/`"false"` string
   values are coerced the same way.

If a corpus suite previously "passed" in Java because of quirk 1–2, it will
now either fail visibly or report an error — that is the point; check the
suite, not the engine.

## 4. From Burp to mitmproxy

The proxy is transport-only: it intercepts, scopes, captures, and applies
engine decisions; no check semantics live in it.

```bash
pip install "./python[proxy]"

# all at once via the CLI
PYTHONPATH=python/src python -m migt proxy \
  --msg-def testdata/headless/msg_def.json \
  --session-ports '{"s1": 8081}' \
  testdata/headless/tests/*.json

# or with a config file
PYTHONPATH=python/src python -m migt proxy --config python/examples/config.toml

# or directly with mitmdump
mitmdump -s python/src/migt/proxy/addon.py \
  --set migt_msg_def=testdata/headless/msg_def.json \
  --set migt_suites=testdata/headless/tests/test_presence.json \
  --set 'migt_session_ports={"s1": 8081}'
```

### CA bootstrap

mitmproxy signs intercepted TLS with its own CA, generated on first run at
`~/.mitmproxy/mitmproxy-ca-cert.pem` (or `~/.mitmproxy/` inside a container —
mount it as a volume to keep it stable across runs):

- **Browser (Firefox):** Settings → Privacy & Security → Certificates →
  View Certificates → Authorities → Import → select
  `mitmproxy-ca-cert.pem` → trust for websites.
- **Chromium-based:** Settings → Security → Manage certificates → Authorities
  → Import (same file).
- **curl / CLI clients:** `curl --proxy http://127.0.0.1:8081 \
  --cacert ~/.mitmproxy/mitmproxy-ca-cert.pem https://target/`
- **OS trust store (Linux, Debian-like):**
  `sudo cp ~/.mitmproxy/mitmproxy-ca-cert.pem /usr/local/share/ca-certificates/mitmproxy-ca.crt && sudo update-ca-certificates`

Point the client for session `s1` at that session's listener port (8081 in
the example). Flows arriving on an unregistered port are recorded as
*unscoped* and never modified.

### Active tests without a browser

`addon.enable_active()` + `ActiveCoordinator.submit(port, op, vars)` reproduce
the Java `waiting`/`resume()` interception bridge: pending operations match
live flows by message type, edits are written back to the flow, and
`then: drop` kills it. Bound the wait with
`--set migt_active_timeout=<seconds>` (0 = wait forever, Java parity).

## 5. Headless usage

```bash
# validate everything, all errors at once
migt validate --msg-def msg_def.json testdata/

# run passively over a directory (recursive discovery; msg_def.json excluded)
migt run --msg-def msg_def.json testdata/ --test "exp parameter" --output results/

# exit codes: 0 = all passed, 1 = failures or setup errors
```

`--output` writes machine-readable JSON (`{"outcomes": [...]}`) for CI-style
consumption; the human summary goes to stdout.

## 6. Prototype limitations

- **No Docker image, SBOM, or CI pipelines** — deferred until the prototype
  is validated against real corpora. A wheel can be built with
  `pip install ./python` or `python -m build` where hatchling is available.
- **Deep Java parity runs are pending**: Java outputs were characterized
  statically (no JVM was available in the build environment). Before relying
  on exact result parity, run the same corpus through the Java tool and diff.
- **The web UI is minimal**: suite browsing, capture-run, and JSON
  validation only; the track editor and live recording stay CLI/proxy-side.
- Playwright browsers must be installed separately
  (`python -m playwright install`) when using the `browser` extra.

## 7. Deprecation of the Java/Burp code

Nothing is removed in this prototype: the Java tool, Burp extension and
Spring demo remain in the repository as the reference implementation. Once
the Python engine is validated against your corpora, remove them in a
separate change after an announced deprecation window (plan stage 7).
