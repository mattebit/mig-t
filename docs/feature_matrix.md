# MIG-T Feature Matrix (Phase 0 — static characterization)

Derived from the `mig-headless` source (commit `e23580f` and its parent
`f6579cd`), without running the Java tool (no JVM available in the migration
environment). Every row maps a current Java behavior to its target Python
module. "Slice 1" marks what the first Python vertical slice
(`migt validate` on the checked-in headless testdata) must cover.

## 1. Language surface — accepted keywords

All keys are literal strings, many containing spaces. The Python parser must
match them exactly.

### 1.1 Test suite / test level

| Key / value | Java source | Python module | Slice 1 |
|---|---|---|---|
| `test suite` (`name`, `description`, `filter messages`) | `Main.readJSON` | `language/test_parser.py` | yes |
| `tests[].test` | `Test` ctor | `language/test_parser.py` | yes |
| `name`, `type` (`passive`\|`active`), `sessions`, `description`, `position`, `operations` | `Test` ctor | `language/test_parser.py` | yes |
| `references`, `violated_properties`, `mitigations`, `affected_entity` | `Test` ctor | `language/test_parser.py` | yes |
| `result` (`correct flow <s>`, `incorrect flow <s>`, `assert_only`) | `Test.ResultType` | `domain/results.py` | yes |
| unknown test key → error | `Test` ctor | `language/test_parser.py` | yes |

### 1.2 Operation level (inside `operations[]`)

| Key / value | Java source | Python module | Slice 1 |
|---|---|---|---|
| `message type` | `Operation` ctor | `language/operation_parser.py` | yes |
| `checks[]` | `Tools.parseChecksFromJSON` | `language/operation_parser.py` | yes |
| `decode operations[]` | `DecodeOperation` ctor | `operations/decode.py` | yes |
| `message operations[]` | `MessageOperation` ctor | `operations/message_edits.py` | yes |
| `edit operations[]` | `EditOperation` ctor | `operations/edit_ops.py` | yes |
| `session operations[]` | `SessionOperation.parseFromJson` | `language/session_operations.py` | yes |
| `preconditions[]` (active only) | `Operation` ctor | `engine/active.py` | yes |
| `action` (`intercept`) | `Operation.Action` | `engine/active.py` | yes |
| `then` (`forward`\|`drop`) | `Operation.Then` | `engine/active.py` | yes |
| `session` / `action` (session-op form: `start`, `pause`, `resume`, `stop`, `clear cookies`) | `SessionOperation.SessionAction` | `engine/active.py` | yes |
| `from session`, `to session`, `save`, `replace request`, `replace response` (active only) | `Operation` ctor | `engine/active.py` | yes |
| `at_hash_verify` | `At_Hash_check` | `operations/at_hash.py` | yes |
| `at_hash_update` | `At_Hash_update` | `operations/at_hash.py` | later (JWT re-signing, crypto extra) |

### 1.3 Checks (`checks[]`, `preconditions[]`, msg-def checks)

| Key / value | Java source | Python module | Slice 1 |
|---|---|---|---|
| `in` (`head`\|`body`\|`url`\|`header`\|`payload`\|`signature`) | `Check.CheckIn` | `checks/evaluator.py` | yes |
| `check <name>` / `check param <name>` | `Check` ctor | `checks/parameters.py` | yes |
| `check regex` | `Check` ctor | `checks/regex.py` | yes |
| `is` / `is not` | `CheckOps` | `checks/evaluator.py` | yes |
| `contains` / `not contains` (string or array) | `CheckOps` | `checks/evaluator.py` | yes |
| `is present` (bool) / `is in` / `is not in` / `is subset of` (array or var name) | `CheckOps` | `checks/evaluator.py` | yes |
| `matches regex` / `not matches regex` | `CheckOps` | `checks/regex.py` | yes |
| `json schema compliant` | `CheckOps` (networknt) | `checks/json_schema.py` | later |
| `use variable` (bool) | `Check` ctor | `domain/variables.py` | yes |
| `url decode` (bool, default true) | `Check` ctor | `checks/parameters.py` | yes |

### 1.4 Message operations

| Key / value | Java source | Python module |
|---|---|---|
| `from` (`url`\|`head`\|`body`) | `HTTPReqRes.MessageSection` | `operations/message.py` |
| `remove parameter`, `remove match word`, `edit`, `edit regex`, `in`, `add`, `this`, `save`, `save match`, `as`, `use`, `encode` | `MessageOperationActions` | `operations/message.py` |
| `type` (`http`\|`generate_poc`) | `MessageOpType` | `operations/poc.py` |
| `template` (`csrf`), `output_path` | `Tools.generate_CSRF_POC` | `operations/poc.py` |
| `url decode` (bool) | `MessageOperation` ctor | `operations/message.py` |

### 1.5 Decode operations

| Key / value | Java source | Python module |
|---|---|---|
| `from` (`head`\|`body`\|`url`\|`jwt header`\|`jwt payload`\|`jwt signature`) | `DecodeOperationFrom` | `operations/decode.py` |
| `decode param` (regex over the selected section) | `DecodeOperation.decodeParam` | `operations/decode.py` |
| `type` (`jwt`\|`xml` — empty allowed = plain) | `DecodeOpType` | `operations/decode.py` |
| encodings (`base64`, `url`, `deflate` — lists allowed, recursive) | `DecodeOperation.Encoding` | `operations/decode.py` |
| nested `decode operations[]`, `checks[]`, `edit operations[]` | `DecodeOperation` ctor | `operations/decode.py` |

### 1.6 Edit operations

| Key / value | Java source | Python module |
|---|---|---|
| `action` (`txt add/edit/remove/save`, `add tag`, `add attribute`, `edit tag`, `edit attribute`, `remove tag`, `remove attribute`, `save tag`, `save attribute`) | `EditOperation.TxtAction`/`XmlAction` | `operations/edit.py` |
| JWT section (`header`\|`payload`\|`signature`) and JWT edit/add/save/remove | `EditOperation.Jwt_section`/`Jwt_action`, `JWT` class | `operations/jwt.py` |
| `occurrency`-style occurrence selection | `XML.editTagAttributes` & co | `operations/xml.py` |

### 1.7 Session tracks (browser)

Ported: `language/track.py` (Track/SessionTrackAction/Marker),
`language/session_operations.py` (session operations),
`sessions/` (Session model + executeSessionOps), `engine/tracks.py`
(ExecuteTrack), `browser/` (driver protocol + Playwright adapter),
`engine/active.py` (session actions + oracles).

| Value | Java source | Python module |
|---|---|---|
| `open`, `click`/`assert click`, `type`, `snapshot`, `diff`, `equals`, `wait`, `set var`, `cookies` (clear cookies), `alert`, `assert open` | `SessionTrackAction.parse_raw_action` | `language/track.py`, `engine/tracks.py` |
| `assert clickable`, `assert not clickable`, `assert visible`, `assert not visible`, `assert element content is/has`, `assert element class is/has`, `assert element has/not has attribute` | `SessionOperation.SessAction` | `language/track.py`, `engine/tracks.py` |
| raw action format `action \| selector_type=selector \| content` | `SessionTrackAction` | `language/track.py` |
| marker syntax `@name`, insertion/removal of track slices | `Marker`, `Track` | `language/track.py` |
| `save`/`insert`/`mark`/`remove` + `range` syntax, targets (`last_action`, `last_click`, `last_open`, `last_url`, `track`, `all_assert`, `.elem`/`.elem.parent`) | `SessionOperation`, `Operation.executeSessionOps` | `language/session_operations.py`, `sessions/operations.py` |
| `start`/`pause`/`resume`/`stop`/`clear cookies` session actions + result oracles | `ExecuteActives` | `engine/active.py` |
| browser driving (locators, waits, alerts, screenshots, cookies) | `ExecuteTrack` + Selenium | `engine/tracks.py` + `browser/base.py`, `browser/playwright_adapter.py` |

## 2. Java class → Python module mapping

| Java class (`tool/src/main/java/migt/`) | Responsibility | Target Python module | Notes |
|---|---|---|---|
| `Tools` | check/op execution, msg-def parsing, var substitution, CSRF POC, batching | `language/`, `checks/`, `operations/` | split by concern |
| `Test`, `TestSuite` | test model, passive execution, logging | `domain/models.py`, `engine/passive.py` | |
| `Operation`, `Module`, `API`, `Operation_API` | operation model + module loader/exporter pattern | `domain/models.py`, `engine/state.py` | replace with explicit context passing |
| `MessageType` | msg-def model and lookup (incl. `response name`/`request name` cloning) | `language/message_types.py` | |
| `Check` | check parsing/evaluation | `checks/evaluator.py` | |
| `MessageOperation` | URL/head/body edits and saves | `operations/message.py` | |
| `DecodeOperation`, `DecodeOperation_API` | decode/encode pipelines (base64/url/deflate, JWT, XML) | `operations/decode.py` | |
| `EditOperation` | txt/xml/jwt edits | `operations/edit.py`, `operations/xml.py`, `operations/jwt.py` | |
| `JWT` | JWT parse/build/sign/check | `operations/jwt.py` | PyJWT/cryptography |
| `XML` | XML edit helpers | `operations/xml.py` | lxml, hardened parser |
| `At_Hash_check`, `At_Hash_update` | OIDC at_hash logic | `operations/jwt.py` | |
| `Var`, `Marker` | variables, track markers | `domain/variables.py`, `domain/sessions.py` | |
| `Session`, `Track`, `SessionTrackAction`, `SessionOperation` | session model/track ops | `domain/sessions.py`, `operations/session.py` | |
| `HTTPReqRes` | HTTP message model incl. Burp constructors, raw build, URL/head/body edit API | `messages/http_message.py`, `messages/raw_codec.py` | core of Phase 4 |
| `Main` | Swing UI + orchestration (INTERCEPT_ENABLED, recording, session_port) | `cli.py`, `engine/scheduler.py` | global state removed |
| `BurpExtender` | Burp entrypoint/proxy listener | `proxy/addon.py` | mitmproxy hooks |
| `ExecuteActives`, `ExecutePassives`, `ExecuteTrack`, `ExecuteActiveListener`, `ExecutePassiveListener`, `ExecuteTrackListener` | execution threads + browser driving | `engine/active.py`, `engine/passive.py`, `browser/` | |
| `ExecuteWebServer` | Jetty `/execute` + `/result` | `api/routes.py` | FastAPI |
| `ParsingException` | language errors | `errors.py` | add source location |
| `burp/*` interfaces | Burp extension API | — | no Python equivalent; not ported |

## 3. Behavior notes to verify against Java goldens

- `Test.execute(messageList, msgTypes)` iterates every message against every
  operation until the first failed operation; applicability is separate from
  pass/fail.
- `MessageType.getFromList` clones and flips direction on
  `response name`/`request name` lookups.
- `HTTPReqRes.build_message` recomputes `Content-Length` and drops it when the
  body becomes empty.
- Headless runner (`headless/src/main/java/demo/App.java`) scans test files
  non-recursively and builds one synthetic `/.well-known/openid-federation`
  exchange (host `relying-party.org:8001`).
- Result rendering: `passed`/`failed`/`not applicable` in `/result`; the Spring
  demo emits `PASSED`/`FAILED` (+ `(nessun messaggio abbinato)` note) and
  replaces `{Receiver}`, `{entity_id}`, `{subordinate_entity_id}`, `{now()}`
  placeholders before execution.

## 4. Slice 1 scope (first Python vertical slice)

- Parse `msg_def.json` and test-suite JSON exactly per the tables in §1.1–1.3
  and the `decode operations` subset of §1.5.
- Strict unknown-key rejection; errors carry file + JSON path.
- `migt validate --msg-def ... --suite ...` CLI, exit code 0/1, all errors
  reported (not first-error abort).
- pytest suite over the checked-in `headless/testdata` fixtures plus negative
  cases.
- Explicitly out of scope for slice 1: execution semantics, operations
  subsections of §1.4/1.6/1.7, proxy, browser, API.
