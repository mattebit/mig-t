"""Command-line interface for the MIG-T Python engine (headless replacement).

``migt validate``: strict parsing of ``msg_def.json`` and test-suite files
with all errors reported (exit code 0 clean / 1 otherwise). Suite arguments
may be files or directories (discovered recursively, like the Java headless
runner; ``msg_def.json`` is never treated as a suite).

``migt run``: passive execution of suites against captured exchanges.
``--openid-federation JWTFILE`` reproduces the Java headless wrapper
(``headless/src/main/java/demo/App.java``): one synthetic
``/.well-known/openid-federation`` exchange built from the JWT text.
Supports ``--test NAME`` selection, ``--output DIR`` (machine-readable
results file) and a final ``SUMMARY`` line.

``migt proxy``: launches mitmdump with the MIG-T addon (plan §5).

``migt api``: serves the API replacing the Spring Boot demo (plan §8).

Exit codes are stable across all execution commands: 0 = success (all tests
passed), 1 = failures, execution or setup errors.
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import tomllib
from dataclasses import replace
from pathlib import Path

from migt import __version__
from migt.engine.passive import TestOutcome, run_suite
from migt.errors import ErrorCollector
from migt.language.message_types import MessageType, parse_message_types
from migt.language.test_parser import parse_test_suite
from migt.messages.http_message import HttpExchange


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load_msg_defs(paths: list[str], errors: ErrorCollector) -> list[MessageType]:
    msg_types: list[MessageType] = []
    for path in paths:
        if not Path(path).is_file():
            errors.add("file not found", source=str(path))
            continue
        msg_types.extend(parse_message_types(_read(Path(path)), errors, source=str(path)))
    return msg_types


def discover_suite_paths(paths: list[str], errors: ErrorCollector) -> list[Path]:
    """Resolve suite arguments to files, expanding directories recursively.

    Mirrors the Java headless runner's recursive discovery. ``msg_def.json``
    files are excluded — they are message definitions, not suites. Missing
    arguments (neither file nor directory) are reported.
    """
    resolved: list[Path] = []
    for arg in paths:
        path = Path(arg)
        if path.is_file():
            resolved.append(path)
        elif path.is_dir():
            resolved.extend(sorted(p for p in path.rglob("*.json") if p.is_file() and p.name != "msg_def.json"))
        else:
            errors.add("file or directory not found", source=str(path))
    return resolved


def _outcome_to_json(outcome: TestOutcome) -> dict:
    return {
        "name": outcome.name,
        "description": outcome.description,
        "passed": outcome.passed,
        "applicable": outcome.applicable,
        "matched": outcome.matched_total,
        "result": outcome.result_string,
        "error": outcome.error,
    }


def _suite_matches_selection(name: str, selection: list[str]) -> bool:
    """``--test`` filter: exact match, falling back to substring.

    An empty selection matches everything.
    """
    if not selection:
        return True
    return any(sel == name or sel in name for sel in selection)


def _write_results(output: str, payload: dict, errors: ErrorCollector) -> Path | None:
    """Write machine-readable results to ``--output`` (file or directory)."""
    target = Path(output)
    if target.suffix != ".json":
        target = target / "results.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        errors.add(f"cannot write results file: {exc}", source=str(target))
        return None
    return target


def cmd_validate(args: argparse.Namespace) -> int:
    errors = ErrorCollector()
    suite_paths = discover_suite_paths(args.suites, errors)

    for path in suite_paths:
        parse_test_suite(_read(path), errors, source=str(path))

    _load_msg_defs(args.msg_def, errors)

    if errors.ok:
        print(f"OK: {len(suite_paths)} suite(s), {len(args.msg_def)} msg-def(s) validated")
        return 0

    print(f"{len(errors.errors)} validation error(s):", file=sys.stderr)
    print(errors.format_all(), file=sys.stderr)
    return 1


def build_synthetic_openid_federation_exchange(jwt_text: str) -> dict:
    """Java headless wrapper parity: build the synthetic OIDC-Federation message.

    Mirrors ``App.buildEntityConfigurationMessage`` byte-for-byte: same request
    line, Host header, response head and raw JWT body. ``request_url`` is
    additionally populated so URL-section checks do not crash (Java left it
    null, which made URL decode ops throw).
    """
    request_lines = [
        "GET /.well-known/openid-federation HTTP/1.1",
        "Host: relying-party.org:8001",
        "Accept: */*",
    ]
    response_lines = [
        "HTTP/1.1 200 OK",
        "Content-Type: application/entity-statement+jwt",
    ]
    request = "\r\n".join(request_lines) + "\r\n\r\n"
    response = "\r\n".join(response_lines) + "\r\n\r\n" + jwt_text.strip()
    return {
        "request": request,
        "response": response,
        "host": "relying-party.org",
        "port": 8001,
        "protocol": "https",
        "request_url": "https://relying-party.org:8001/.well-known/openid-federation",
    }


def _load_exchanges(args: argparse.Namespace, errors: ErrorCollector) -> list[HttpExchange]:
    exchanges: list[HttpExchange] = []

    if args.openid_federation:
        jwt_path = Path(args.openid_federation)
        if not jwt_path.is_file():
            errors.add("file not found", source=str(jwt_path))
            return exchanges
        doc = build_synthetic_openid_federation_exchange(_read(jwt_path))
        exchanges.append(HttpExchange.from_raw(
            request=doc["request"].encode("utf-8"),
            response=doc["response"].encode("utf-8"),
            host=doc["host"], port=doc["port"], protocol=doc["protocol"],
            request_url=doc["request_url"],
        ))
        return exchanges

    if args.messages:
        path = Path(args.messages)
        if not path.is_file():
            errors.add("file not found", source=str(path))
            return exchanges
        try:
            data = json.loads(_read(path))
        except json.JSONDecodeError as exc:
            errors.add(f"invalid JSON in exchange file: {exc}", source=str(path))
            return exchanges
        for i, doc in enumerate(data.get("exchanges", [])):
            request = _b64_or_text(doc.get("request"))
            response = _b64_or_text(doc.get("response"))
            exchanges.append(HttpExchange.from_raw(
                request=request,
                response=response,
                index=i,
                host=doc.get("host", ""),
                port=int(doc.get("port", -1)),
                protocol=doc.get("protocol", ""),
                request_url=doc.get("request_url", ""),
            ))
    return exchanges


def _b64_or_text(value: str | None) -> bytes | None:
    if value is None:
        return None
    if value.startswith("b64:"):
        return base64.b64decode(value[4:])
    return value.encode("utf-8")


def cmd_run(args: argparse.Namespace) -> int:
    errors = ErrorCollector()
    msg_types = _load_msg_defs(args.msg_def, errors)
    exchanges = _load_exchanges(args, errors)
    suite_paths = discover_suite_paths(args.suites, errors)
    selection = list(args.test or [])

    all_outcomes: list[tuple[str, TestOutcome]] = []
    for path in suite_paths:
        parse_errors = ErrorCollector()
        suite = parse_test_suite(_read(path), parse_errors, source=str(path))
        if not parse_errors.ok:
            print(f"{path}: {len(parse_errors.errors)} validation error(s) — skipping", file=sys.stderr)
            errors.extend(parse_errors, prefix="")
            continue
        tests = [t for t in suite.tests if _suite_matches_selection(t.name, selection)]
        outcomes = run_suite(replace(suite, tests=tests), msg_types, exchanges)
        all_outcomes.extend((str(path), o) for o in outcomes)

        for outcome in outcomes:
            print(f"[{path.name}] {outcome.name}: {outcome.result_string}"
                  f" (matched={outcome.matched_total})")

    if all_outcomes:
        passed = sum(1 for _, o in all_outcomes if o.passed is True)
        failed = sum(1 for _, o in all_outcomes if o.passed is False)
        errored = sum(1 for _, o in all_outcomes if o.passed is None)
        print(f"SUMMARY: {len(all_outcomes)} test(s): {passed} passed, {failed} failed, {errored} error(s)")

    payload = {"outcomes": [_outcome_to_json(o) for _, o in all_outcomes]}
    if args.json:
        print(json.dumps(payload, indent=2))

    if args.output:
        target = _write_results(args.output, payload, errors)
        if target is not None:
            print(f"results written to {target}")

    if not errors.ok:
        print(f"{len(errors.errors)} setup/validation error(s):", file=sys.stderr)
        print(errors.format_all(), file=sys.stderr)
        return 1

    failed = [o for _, o in all_outcomes if o.passed is not True]
    return 1 if failed else 0


# --- migt proxy -----------------------------------------------------------------


def build_mitmdump_command(
    msg_def: list[str],
    suites: list[str],
    session_ports: str,
    passive: bool = True,
    listen_host: str = "127.0.0.1",
    listen_port: int = 8080,
    executable: str | None = None,
) -> tuple[list[str], str]:
    """Build the ``mitmdump`` command line running the MIG-T addon.

    Returns ``(command, error)``; ``command`` is empty when mitmdump is not
    installed (the ``proxy`` extra). Options are passed through mitmproxy's
    ``--set``; sequence options are comma-joined (mitmproxy's option parser
    splits them back into a list).
    """
    bin_path = shutil.which(executable or "mitmdump")
    if bin_path is None:
        return [], "mitmdump not found — install mitmproxy (pip install 'migt[proxy]' or pip install mitmproxy)"
    from migt.proxy import addon as addon_module

    addon = Path(addon_module.__file__)
    cmd = [
        bin_path,
        "--listen-host", listen_host,
        "--listen-port", str(listen_port),
        "--scripts", str(addon),
        "--set", f"migt_session_ports={session_ports}",
        "--set", f"migt_passive={'true' if passive else 'false'}",
    ]
    if msg_def:
        cmd += ["--set", "migt_msg_def=" + ",".join(msg_def)]
    if suites:
        cmd += ["--set", "migt_suites=" + ",".join(suites)]
    return cmd, ""


def cmd_proxy(args: argparse.Namespace) -> int:
    msg_def = list(args.msg_def or [])
    suites = list(args.suites or [])
    session_ports = args.session_ports or "{}"
    listen_port = args.listen_port
    listen_host = args.listen_host

    if args.config:
        config_path = Path(args.config)
        if not config_path.is_file():
            print(f"config file not found: {config_path}", file=sys.stderr)
            return 1
        try:
            cfg = tomllib.loads(config_path.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, OSError) as exc:
            print(f"invalid config: {exc}", file=sys.stderr)
            return 1
        msg_def = list(cfg.get("msg_def", msg_def))
        suites = list(cfg.get("suites", suites))
        session_ports = cfg.get("session_ports", session_ports)
        if isinstance(session_ports, dict):
            session_ports = json.dumps(session_ports)
        listen_port = int(cfg.get("listen_port", listen_port))
        listen_host = str(cfg.get("listen_host", listen_host))

    cmd, error = build_mitmdump_command(
        msg_def=msg_def, suites=suites, session_ports=session_ports,
        passive=not args.no_passive,
        listen_host=listen_host, listen_port=listen_port,
    )
    if error:
        print(error, file=sys.stderr)
        return 1

    print("mitmdump:", " ".join(cmd))
    try:
        return subprocess.run(cmd).returncode
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"cannot start mitmdump: {exc}", file=sys.stderr)
        return 1


# --- migt api --------------------------------------------------------------------


def cmd_api(args: argparse.Namespace) -> int:
    from migt.api.http_server import create_server
    from migt.api.service import ApiService

    testdata = Path(args.testdata)
    if not testdata.is_dir():
        print(f"testdata directory not found: {testdata}", file=sys.stderr)
        return 1

    if args.fastapi:
        try:
            import uvicorn

            from migt.api.fastapi_app import create_app
        except ImportError as exc:
            print(f"the FastAPI server requires the 'api' extra: {exc}", file=sys.stderr)
            return 1
        uvicorn.run(create_app(testdata), host=args.host, port=args.port)
        return 0

    server = create_server(ApiService(testdata), args.host, args.port)
    print(f"migt API listening on http://{args.host}:{server.server_address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="migt", description="MIG-T test engine (Python)")
    parser.add_argument("--version", action="version", version=f"migt {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="validate msg_def.json and test suites")
    validate.add_argument("--msg-def", action="append", default=[], help="path to a msg_def.json (repeatable)")
    validate.add_argument("suites", nargs="*", help="paths to test-suite JSON files")
    validate.set_defaults(func=cmd_validate)

    run = subparsers.add_parser("run", help="execute test suites passively")
    run.add_argument("--msg-def", action="append", default=[], help="path to a msg_def.json (repeatable)")
    run.add_argument("--messages", help="JSON file with captured exchanges")
    run.add_argument(
        "--openid-federation",
        help="JWT file: build the Java-headless synthetic OIDC-Federation exchange",
    )
    run.add_argument("--json", action="store_true", help="also print machine-readable JSON results")
    run.add_argument("--test", action="append", default=[], metavar="NAME",
                     help="only run tests whose name matches (exact, else substring; repeatable)")
    run.add_argument("--output", metavar="DIR_OR_JSON",
                     help="write machine-readable results to this file or directory (results.json)")
    run.add_argument("suites", nargs="*", help="paths to test-suite JSON files (or directories, discovered recursively)")
    run.set_defaults(func=cmd_run)

    proxy = subparsers.add_parser("proxy", help="launch mitmdump with the MIG-T addon (Burp replacement)")
    proxy.add_argument("--config", metavar="CONFIG.toml", help="TOML config: msg_def, suites, session_ports, listen_host, listen_port")
    proxy.add_argument("--msg-def", action="append", default=[], help="path to a msg_def.json (repeatable)")
    proxy.add_argument("--session-ports", default="{}", metavar="JSON",
                       help='JSON mapping of session name to listener port, e.g. \'{"s1": 8081}\'')
    proxy.add_argument("--listen-host", default="127.0.0.1")
    proxy.add_argument("--listen-port", type=int, default=8080)
    proxy.add_argument("--no-passive", action="store_true", help="do not execute passive suites on capture")
    proxy.add_argument("suites", nargs="*", help="paths to test-suite JSON files executed passively")
    proxy.set_defaults(func=cmd_proxy)

    api = subparsers.add_parser("api", help="serve the API replacing the Spring Boot demo")
    api.add_argument("--testdata", default="testdata", help="testdata directory containing msg_def.json and tests/")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8000)
    api.add_argument("--fastapi", action="store_true", help="serve via FastAPI/uvicorn (requires the 'api' extra)")
    api.set_defaults(func=cmd_api)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
