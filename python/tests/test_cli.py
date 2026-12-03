"""Phase 9 CLI/headless replacement tests: discovery, selection, output,
``migt proxy`` and ``migt api`` wiring."""

import json
import subprocess
from pathlib import Path

import pytest

from migt.cli import (
    build_mitmdump_command,
    cmd_api,
    cmd_proxy,
    discover_suite_paths,
    main,
)
from migt.errors import ErrorCollector

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "headless"


# --- suite discovery -----------------------------------------------------------

def test_discover_single_file():
    paths = discover_suite_paths([str(FIXTURES / "tests" / "test_presence.json")], ErrorCollector())
    assert [p.name for p in paths] == ["test_presence.json"]


def test_discover_directory_recursively_excluding_msg_def():
    paths = discover_suite_paths([str(FIXTURES)], ErrorCollector())
    names = {p.name for p in paths}
    assert names == {"test_presence.json", "test_exp_presence.json"}
    # sorted order
    assert [p.name for p in paths] == sorted(p.name for p in paths)


def test_discover_reports_missing():
    errors = ErrorCollector()
    discover_suite_paths(["/nope/missing.json"], errors)
    assert not errors.ok
    assert "not found" in errors.errors[0].message


# --- run: selection, output, exit codes ------------------------------------------

def _run_argv(*extra: str) -> list[str]:
    return [
        "run",
        "--msg-def", str(FIXTURES / "msg_def.json"),
        "--openid-federation", str(FIXTURES / "openid-federation"),
        str(FIXTURES),
        *extra,
    ]


def test_run_directory_discovers_and_passes(capsys):
    code = main(_run_argv())
    out = capsys.readouterr().out
    assert code == 0
    assert "SUMMARY: 2 test(s): 2 passed, 0 failed, 0 error(s)" in out


def test_run_selects_test_by_substring(capsys):
    code = main(_run_argv("--test", "exp parameter"))
    out = capsys.readouterr().out
    assert code == 0
    assert "SUMMARY: 1 test(s): 1 passed" in out
    assert "exp parameter" in out
    assert "alg is not none" not in out


def test_run_output_writes_results(tmp_path, capsys):
    target = tmp_path / "results"
    code = main(_run_argv("--json", "--output", str(target)))
    out = capsys.readouterr().out
    assert code == 0
    assert "results written to" in out
    results_file = target / "results.json"
    data = json.loads(results_file.read_text(encoding="utf-8"))
    assert [o["passed"] for o in data["outcomes"]] == [True, True]


def test_run_output_explicit_json_file(tmp_path):
    target = tmp_path / "custom.json"
    code = main(_run_argv("--output", str(target)))
    assert code == 0
    assert json.loads(target.read_text(encoding="utf-8"))["outcomes"]


def test_run_failing_suite_exit_code(tmp_path, capsys):
    suite = tmp_path / "failing.json"
    suite.write_text(json.dumps({
        "test suite": {"name": "s", "description": "d", "filter messages": True},
        "tests": [{"test": {
            "name": "unmatched", "description": "d", "position": "p",
            "type": "passive", "sessions": ["s1"],
            "operations": [{"message type": "Token request"}],
        }}],
    }), encoding="utf-8")
    code = main([
        "run", "--msg-def", str(FIXTURES / "msg_def.json"),
        "--openid-federation", str(FIXTURES / "openid-federation"),
        str(suite),
    ])
    out = capsys.readouterr().out
    assert code == 1
    assert "SUMMARY: 1 test(s): 0 passed," in out


def test_validate_directory(capsys):
    code = main(["validate", "--msg-def", str(FIXTURES / "msg_def.json"), str(FIXTURES)])
    out = capsys.readouterr().out
    assert code == 0
    assert "2 suite(s)" in out


# --- migt proxy -------------------------------------------------------------------

def test_build_mitmdump_command_values():
    cmd, err = build_mitmdump_command(
        ["md.json"], ["a.json", "b.json"], '{"s1": 8081}',
        passive=False, listen_port=9090, executable="/bin/sh",
    )
    assert err == ""
    assert "/bin/sh" == cmd[0]
    assert "--listen-port" in cmd and "9090" in cmd
    joined = " ".join(cmd)
    assert "migt_msg_def=md.json" in joined
    assert "migt_suites=a.json,b.json" in joined
    assert 'migt_session_ports={"s1": 8081}' in joined
    assert "migt_passive=false" in joined
    assert any(arg.endswith("proxy/addon.py") for arg in cmd)


def test_build_mitmdump_command_missing_binary():
    cmd, err = build_mitmdump_command([], [], "{}", executable="migt-no-such-binary")
    assert cmd == []
    assert "mitmdump not found" in err


def test_cmd_proxy_missing_binary(capsys):
    code = cmd_proxy(_Namespace(msg_def=[], suites=[], session_ports="{}",
                                no_passive=False, listen_port=8080,
                                listen_host="127.0.0.1", config=None))
    out = capsys.readouterr()
    assert code == 1
    assert "mitmdump not found" in out.err


def test_cmd_proxy_config_and_launch(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        'msg_def = ["md.json"]\nsuites = ["t1.json"]\nsession_ports = { s1 = 8081 }\n'
        "listen_port = 9090\n",
        encoding="utf-8",
    )
    captured = {}

    def fake_build(*args, **kwargs):
        captured.update(kwargs)
        return ["/bin/true"], ""

    monkeypatch.setattr("migt.cli.build_mitmdump_command", fake_build)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: type("R", (), {"returncode": 0})())
    ns = _Namespace(msg_def=[], suites=[], session_ports="{}", no_passive=False,
                    listen_port=8080, listen_host="127.0.0.1", config=str(cfg))
    assert cmd_proxy(ns) == 0
    assert captured["msg_def"] == ["md.json"]
    assert captured["suites"] == ["t1.json"]
    assert json.loads(captured["session_ports"]) == {"s1": 8081}
    assert captured["listen_port"] == 9090
    assert captured["passive"] is True


def test_cmd_proxy_missing_config(capsys):
    code = cmd_proxy(_Namespace(msg_def=[], suites=[], session_ports="{}",
                                no_passive=False, listen_port=8080,
                                listen_host="127.0.0.1", config="/nope/config.toml"))
    assert code == 1
    assert "config file not found" in capsys.readouterr().err


class _Namespace:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class _Namespace:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


# --- migt api -----------------------------------------------------------------------

def test_cmd_api_missing_testdata(tmp_path, capsys):
    code = cmd_api(_Namespace(testdata=str(tmp_path / "nope"), host="127.0.0.1",
                              port=0, fastapi=False))
    assert code == 1
    assert "testdata directory not found" in capsys.readouterr().err


def test_cmd_api_fastapi_extra_missing(tmp_path, capsys):
    testdata = tmp_path / "testdata"
    testdata.mkdir()
    code = cmd_api(_Namespace(testdata=str(testdata), host="127.0.0.1",
                              port=0, fastapi=True))
    assert code == 1
    assert "'api' extra" in capsys.readouterr().err


def test_cmd_api_serves_and_shuts_down(tmp_path):
    """Positive path: real server, one request, clean shutdown."""
    import threading
    import urllib.request

    from migt.api.http_server import create_server
    from migt.api.service import ApiService

    testdata = FIXTURES  # has msg_def.json + tests/
    server = create_server(ApiService(testdata), "127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tests/selectprotocol") as resp:
            payload = json.loads(resp.read())
        assert isinstance(payload, list)
    finally:
        server.shutdown()
