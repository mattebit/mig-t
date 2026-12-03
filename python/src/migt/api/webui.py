"""Single-page web UI for the MIG-T API (plan §10: small web UI).

A zero-dependency replacement for the Swing GUI's most-used flows: browse the
bundled test suites, inspect their JSON, run a suite's passive tests against a
browser capture, and validate pasted suite JSON with the parser's full
diagnostics. Served by the stdlib dev server at ``GET /``; no build step.

Not part of the Java demo API — deliberately minimal. The Swing UI's
browser-automation flows (track editor, live recording) need the proxy and
browser extras and are not covered here; per the plan they stay behind the
API/CLI surfaces.
"""

from __future__ import annotations

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MIG-T</title>
<style>
  :root { --line:#d0d7de; --bg:#f6f8fa; --ok:#1a7f37; --bad:#cf222e; --warn:#9a6700; }
  body { font: 14px/1.45 system-ui, sans-serif; margin: 0; color: #1f2328; }
  header { background: #24292f; color: #fff; padding: .6rem 1rem; }
  header h1 { font-size: 1rem; margin: 0; display: inline; }
  header span { opacity: .7; font-size: .8rem; margin-left: .6rem; }
  main { max-width: 60rem; margin: 0 auto; padding: 1rem; }
  section { border: 1px solid var(--line); border-radius: 6px; margin-bottom: 1rem; background: #fff; }
  section > h2 { font-size: .9rem; margin: 0; padding: .5rem .8rem; background: var(--bg); border-bottom: 1px solid var(--line); }
  .body { padding: .8rem; }
  label { display: block; font-size: .78rem; color: #57606a; margin: .4rem 0 .15rem; }
  input, select, textarea { width: 100%; box-sizing: border-box; font: inherit; padding: .3rem .4rem; border: 1px solid var(--line); border-radius: 4px; }
  textarea { font-family: ui-monospace, monospace; font-size: .82rem; }
  button { font: inherit; padding: .3rem .8rem; border: 1px solid var(--line); border-radius: 4px; background: var(--bg); cursor: pointer; margin-top: .5rem; }
  button.primary { background: #1f6feb; border-color: #1f6feb; color: #fff; }
  button:disabled { opacity: .5; cursor: default; }
  .cols { display: flex; gap: 1rem; flex-wrap: wrap; }
  .cols > div { flex: 1 1 12rem; }
  ul.suites { list-style: none; margin: 0; padding: 0; max-height: 22rem; overflow: auto; border: 1px solid var(--line); border-radius: 4px; }
  ul.suites li { padding: .25rem .5rem; border-bottom: 1px solid var(--line); cursor: pointer; font-family: ui-monospace, monospace; font-size: .78rem; word-break: break-all; }
  ul.suites li:hover { background: #ddf4ff; }
  ul.suites li.sel { background: #ddf4ff; outline: 1px solid #1f6feb; }
  table { border-collapse: collapse; width: 100%; font-size: .82rem; }
  th, td { border: 1px solid var(--line); padding: .3rem .45rem; text-align: left; vertical-align: top; }
  th { background: var(--bg); }
  .ok { color: var(--ok); font-weight: 600; }
  .bad { color: var(--bad); font-weight: 600; }
  .warn { color: var(--warn); }
  pre { background: var(--bg); border: 1px solid var(--line); border-radius: 4px; padding: .6rem; overflow: auto; max-height: 20rem; font-size: .78rem; }
  .muted { color: #57606a; font-size: .8rem; }
  .err { color: var(--bad); font-family: ui-monospace, monospace; font-size: .78rem; white-space: pre-wrap; }
  #summary { font-weight: 600; }
</style>
</head>
<body>
<header><h1>MIG-T</h1><span>python engine &middot; web UI (plan &sect;10)</span></header>
<main>

<section>
  <h2>1 &middot; Test suites</h2>
  <div class="body">
    <div class="cols">
      <div>
        <label for="protocol">Protocol</label>
        <select id="protocol"><option value="">loading&hellip;</option></select>
        <button id="reload">Reload suites</button>
      </div>
      <div style="flex-basis: 20rem;">
        <label>Suite files</label>
        <ul id="suites" class="suites"><li class="muted">select a protocol</li></ul>
      </div>
      <div style="flex-basis: 24rem;">
        <label>Suite JSON</label>
        <pre id="suiteDoc">select a suite on the left</pre>
      </div>
    </div>
  </div>
</section>

<section>
  <h2>2 &middot; Run suite against a browser capture</h2>
  <div class="body">
    <div class="cols">
      <div>
        <label>Capture URL</label>
        <input id="capUrl" value="https://relying-party.org:8001/.well-known/openid-federation">
        <label>Status</label>
        <input id="capStatus" value="200">
        <label>Protocol folder</label>
        <input id="capProtocol" value="OIDC_FEDERATION_1.1">
        <label>Entity folder</label>
        <input id="capEntity" value="Intermediate">
        <label>Type folder</label>
        <input id="capType" value="EC">
      </div>
      <div style="flex-basis: 30rem;">
        <label>Response body (JWT)</label>
        <textarea id="capBody" rows="6" spellcheck="false"></textarea>
        <button id="run" class="primary">Run suite</button>
        <span id="runInfo" class="muted"></span>
      </div>
    </div>
    <p id="summary" class="muted"></p>
    <table id="results" hidden><thead><tr><th>Test</th><th>Result</th><th>Position</th><th>Description</th></tr></thead><tbody></tbody></table>
  </div>
</section>

<section>
  <h2>3 &middot; Validate suite JSON</h2>
  <div class="body">
    <textarea id="validateSrc" rows="8" spellcheck="false" placeholder='{"test suite": {...}, "tests": [...]}'></textarea>
    <button id="validate" class="primary">Validate</button>
    <p id="validateOut" class="muted"></p>
  </div>
</section>

</main>
<script>
"use strict";
const $ = (id) => document.getElementById(id);
let selectedPath = null;

async function jfetch(url, opts) {
  const resp = await fetch(url, opts);
  const body = await resp.json();
  if (!resp.ok) throw new Error(body.error || resp.statusText);
  return body;
}

async function loadProtocols() {
  try {
    const protocols = await jfetch("/api/tests/selectprotocol");
    const sel = $("protocol");
    sel.innerHTML = protocols.map((p) => `<option>${p}</option>`).join("");
    if (protocols.length) await loadSuites();
  } catch (err) { $("suites").innerHTML = `<li class="err">${err.message}</li>`; }
}

async function loadSuites() {
  const protocol = $("protocol").value;
  const list = $("suites");
  list.innerHTML = '<li class="muted">loading&hellip;</li>';
  try {
    const data = await jfetch(`/api/tests/suites?protocol=${encodeURIComponent(protocol)}`);
    list.innerHTML = data.suites.length
      ? data.suites.map((s) => `<li data-path="${s.path}" title="${s.path}">${s.name}</li>`).join("")
      : '<li class="muted">no suite files</li>';
    for (const li of list.querySelectorAll("li[data-path]")) {
      li.addEventListener("click", () => selectSuite(li));
    }
  } catch (err) { list.innerHTML = `<li class="err">${err.message}</li>`; }
}

async function selectSuite(li) {
  for (const other of $("suites").children) other.classList.remove("sel");
  li.classList.add("sel");
  selectedPath = li.dataset.path;
  $("suiteDoc").textContent = "loading\u2026";
  try {
    const doc = await jfetch(`/api/tests/suite?path=${encodeURIComponent(selectedPath)}`);
    $("suiteDoc").textContent = JSON.stringify(doc, null, 2);
    $("validateSrc").value = JSON.stringify(doc, null, 2);
  } catch (err) { $("suiteDoc").textContent = "error: " + err.message; }
}

async function runSuite() {
  if (!selectedPath) { $("runInfo").textContent = "select a suite first"; return; }
  const capture = {
    url: $("capUrl").value,
    method: "GET",
    status: Number($("capStatus").value) || 200,
    statusText: "OK",
    requestHeaders: { Host: "relying-party.org:8001", Accept: "*/*" },
    responseHeaders: { "Content-Type": "application/entity-statement+jwt" },
    protocol: $("capProtocol").value,
    entityFederationType: $("capEntity").value,
    type: $("capType").value,
    body: $("capBody").value,
  };
  $("run").disabled = true;
  $("runInfo").textContent = "running\u2026";
  try {
    const data = await jfetch("/api/tests/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: selectedPath, capture }),
    });
    $("summary").textContent = data.result;
    const table = $("results");
    table.hidden = false;
    table.querySelector("tbody").innerHTML = data.tests.map((t) => {
      const cls = t.message.startsWith("PASSED") ? "ok" : (t.message.startsWith("ERRORE") ? "warn" : "bad");
      return `<tr><td>${t.testName}</td><td class="${cls}">${t.message}</td><td>${t.positionJWT || ""}</td><td class="muted">${t.description || ""}</td></tr>`;
    }).join("");
    $("runInfo").textContent = `${data.tests.length} outcome(s)`;
  } catch (err) {
    $("runInfo").textContent = "";
    $("summary").textContent = "error: " + err.message;
  } finally { $("run").disabled = false; }
}

async function validate() {
  const out = $("validateOut");
  let payload;
  try { payload = $("validateSrc").value; JSON.parse(payload); }
  catch (err) { out.className = "err"; out.textContent = "invalid JSON: " + err.message; return; }
  try {
    const data = await jfetch("/api/validate", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: payload,
    });
    if (data.ok) { out.className = "ok"; out.textContent = "OK \u2014 suite is valid"; }
    else {
      out.className = "err";
      out.textContent = data.errors.map((e) => `${e.path || "suite"}: ${e.message}`).join("\\n");
    }
  } catch (err) { out.className = "err"; out.textContent = err.message; }
}

$("reload").addEventListener("click", loadSuites);
$("run").addEventListener("click", runSuite);
$("validate").addEventListener("click", validate);
loadProtocols();
</script>
</body>
</html>
"""


def get_index_html() -> str:
    """The UI page (kept in a function so handlers can import lazily)."""
    return INDEX_HTML
