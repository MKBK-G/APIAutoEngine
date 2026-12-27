"""Synthetic tests for the unified file. Do not invoke a generic YAML over HTTP."""
from pathlib import Path
import os
import subprocess
import sys

ENGINE = Path(__file__).resolve().parents[1]
TARGET = "tests/test_yaml_cases.py"
PROJECT = ENGINE / "tests" / "testcases" / "token_readonly"
OPTION = "--token-readonly="
NAME = "API-A-O-SCOPE"
WIRE = "API-00-O-WIRE-TX"

_GUARD = r"""
import sys, site
sys.path[:0] = [sys.argv[1], sys.argv[2], site.getusersitepackages(), *site.getsitepackages()]
def deny_private(event, args):
    if event.startswith('socket.') or event in ('subprocess.Popen', 'os.system'):
        raise AssertionError('unexpected transport')
    if event == 'open' and isinstance(args[0], str):
        p = args[0].lower().replace(chr(92), '/')
        if ('/apiautoengine/config/' in p or '/agent-session-attachments/' in p or
                '/dsh-testbench/' in p or p.endswith('/shared_login.yaml')):
            raise AssertionError('private files forbidden')
sys.addaudithook(deny_private)
"""


def _child(source, *args, cwd=ENGINE):
    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_ADDOPTS="", PYTEST_PLUGINS="")
    return subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-", str(ENGINE),
                           str(ENGINE.parent / "UIAutoEngine"), *args], env=env, cwd=cwd,
                          input=_GUARD + source, text=True, encoding="utf8", capture_output=True, timeout=45)


def _collect(*selectors, collect=True):
    # No invocation of the generic templates. Even a bad selection cannot acquire kw.
    assert collect or selectors
    source = r"""
import pytest
class NoExecution:
    def pytest_runtest_setup(self, item):
        raise AssertionError("must not enter test setup")
raise SystemExit(pytest.main(sys.argv[3:], plugins=[NoExecution()]))
"""
    options = ["-q", "-p", "no:cacheprovider", "-o", "addopts=", TARGET]
    if collect:
        options.append("--collect-only")
    proc = _child(source, *options, *(OPTION + selector for selector in selectors))
    prefix = TARGET + "::test_yaml_case["
    names = [line[len(prefix):-1] for line in proc.stdout.splitlines() if line.startswith(prefix)]
    return proc.returncode, names


def test_default_collection_and_synthetic_old_call(monkeypatch):
    from tests import test_yaml_cases as entry
    from core import yaml_runner
    from core.context import TestContext
    from keywords.assertions import AssertKeywords
    from types import SimpleNamespace
    names = ["company_chat_model_call", "company_onboarding", "login"]
    assert _collect() == (0, names)
    seen = []

    def fake_load(path):
        seen.append(Path(path).stem)
        return {"case": {"steps": [{"assert_status": 200}]}}

    monkeypatch.setattr(yaml_runner, "load_case", fake_load)
    kw = AssertKeywords()
    kw.ctx = TestContext({})
    kw.ctx.last_response = SimpleNamespace(status_code=200)
    entry.test_yaml_case(kw, str(PROJECT.parent / (names[0] + ".yaml")))
    assert seen == names[:1]


def test_explicit_inventory_and_exact_name():
    ids = sorted(path.stem for path in PROJECT.rglob("*.yaml"))
    assert len(ids) == len(set(ids)) == 161 and sum("-WIRE-" in name for name in ids) == 4
    assert _collect("all") == (0, ids)
    for selected in (WIRE, NAME, "API-R-00-CROSS", "SMK-02-1", "API-A-O"):
        assert _collect(selected) == (0, [selected])


def test_no_loose_selection_or_implicit_live_execution():
    for bad in (("",), ("ALL",), ("API-00-O-WIRE",), ("login",), ("../login",), ("all", NAME)):
        rc, names = _collect(*bad)
        assert rc != 0 and not names
    for name in ("all", NAME):
        rc, names = _collect(name, collect=False)
        assert rc != 0 and not names


def test_generic_runner_cannot_open_protected_cases(monkeypatch):
    import pytest
    from tests import test_yaml_cases as entry
    from core import yaml_runner
    monkeypatch.setattr(yaml_runner, "load_case", lambda path: pytest.fail("generic opened project"))
    with pytest.raises(ValueError):
        entry.test_yaml_case(None, PROJECT / "运营端" / (NAME + ".yaml"))


def _probe(case):
    """Run inside the workbench interpreter, with pytest and conftest imports forbidden."""
    from hashlib import sha256
    import inspect
    from unittest.mock import patch
    import yaml
    from tests import test_yaml_cases as entry

    assert str(inspect.signature(entry.run_scoped)) == "(request)"
    assert str(inspect.signature(entry.run_authorized)) == "(request, *, runtime)"
    assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
    assert Path.cwd() != ENGINE

    def request_for(name):
        raw = next(PROJECT.rglob(name + ".yaml")).read_bytes()
        return dict(scriptId=name, fileSha256=sha256(raw).hexdigest(), version="f"*64,
                    steps=yaml.safe_load(raw)["case"]["steps"], batchId="12345678-1234-4abc-8123-123456789abc")

    req = request_for(NAME)
    assert entry.run_scoped(req)["code"] == "authorization"
    assert entry.run_scoped(request_for(WIRE))["code"] == "blocked"
    assert entry.run_scoped(dict(req, scriptId="../login"))["code"] == "invalid"
    assert entry.run_scoped(dict(req, steps=req["steps"][:-1]))["code"] == "invalid"
    assert entry.run_scoped(dict(req, runtime=True))["code"] == "invalid"
    assert entry.run_authorized(req, runtime=None)["code"] == "authorization"
    reads, calls, shutdown = [], [], []
    from core import model_scenes_live as live
    origin = "https://scope.invalid"

    def runtime(consume):
        calls.append(True)
        binding = {k: req[k] for k in ("scriptId", "fileSha256", "version", "batchId")}
        binding.update(environment="测试环境", role="ops")
        if case == "version":
            binding["version"] = "a" * 64
        slots = dict(DSH_TEST_OPS_ACCOUNT="ExampleOperator", DSH_TEST_OPS_PASSWORD="synthetic-only")
        consume(binding, origin, slots)
        assert not slots

    def auth(conn, record, kind, params=None, token=None):
        reads.append(kind)
        record["requests"].append({"step": kind})
        return {"public": {}, "login": "mock", "status": {"canLogin": True}}[kind]

    def metadata(conn, record, source, params, token):
        assert source == NAME and params is None
        reads.append(source)
        record["requests"].append({"step": source})
        return 200, dict(code=200, data=dict(monthlyNewEntryCount=0,
                                             pendingSelfApplyCount=-1 if case == "assertion" else 0))

    def edited(path):
        raw = read_bytes(path)
        return raw + b"\n# metadata drift\n" if path.stem == NAME else raw

    read_bytes = Path.read_bytes
    with patch.object(Path, "read_bytes", edited):
        changed = request_for(NAME)
        out = entry.run_authorized(changed, runtime=runtime)
        assert out["code"] == "blocked" and out["reason"] == "approval_drift"
    assert entry.run_authorized(request_for(WIRE), runtime=runtime)["code"] == "blocked"
    assert not reads and not calls
    from types import SimpleNamespace
    with (patch.object(live, "approved_site", return_value=("scope.invalid", 443)),
          patch.object(live.auth, "connect", return_value=SimpleNamespace(close=lambda: shutdown.append(True))),
          patch.object(live.auth, "call", auth), patch.object(live, "login_body", return_value={}),
          patch.object(live, "metadata_request", metadata)):
        result = entry.run_authorized(req, runtime=runtime)
        assert entry.run_authorized(req, runtime=runtime)["code"] == "authorization"
    assert calls == [True]
    if case == "version":
        assert not reads and not shutdown and result["code"] == "authorization"
    else:
        assert reads == ["public", "login", "status", NAME] and shutdown == [True]
        if case == "assertion":
            assert (result["status"], result["code"], result["index"]) == ("failed", "assertion", 5)
        else:
            assert result == dict(status="passed", code="ok", total=6, passed=6, assertions=4, index=0)
    assert "pytest" not in sys.modules and "tests.conftest" not in sys.modules


def test_bridge_isolated_import_and_dispatch():
    source = r"""
from tests.test_yaml_entry import _deny_test_imports, _probe
_deny_test_imports()
_probe(sys.argv[3])
print('ok')
"""
    for case in ("version", "success", "assertion"):
        result = _child(source, case, cwd=os.environ.get("TEMP", sys.base_prefix))
        assert (result.returncode, result.stdout.strip(), bool(result.stderr)) == (0, "ok", False), case


def _deny_test_imports():
    class DenyTestImports:
        def find_spec(self, fullname, *args):
            if fullname.split(".")[0] in ("pytest", "_pytest") or fullname.endswith("conftest"):
                raise ImportError("test framework not available")
    sys.meta_path.insert(0, DenyTestImports())


def _step_probe():
    import inspect
    import time
    from types import SimpleNamespace
    from unittest.mock import patch
    from core import yaml_runner
    from core.context import TestContext
    from keywords.assertions import AssertKeywords
    from keywords.variables import VariableKeywords
    from keywords.utils import UtilKeywords
    from tests.test_yaml_cases import run_yaml_step

    class Keywords(AssertKeywords, VariableKeywords, UtilKeywords):
        pass

    assert str(inspect.signature(run_yaml_step)) == "(*, step, index, kw, ctx)"
    ctx = TestContext({"variables": {"base_url": "https://unit.invalid"}})
    kw = Keywords()
    kw.ctx = ctx
    response = SimpleNamespace(status_code=200, text="good", json=lambda: {"count": 2, "flag": False})
    ctx.last_response = response

    def invoke(i, step):
        assert run_yaml_step(step=step, index=i, kw=kw, ctx=ctx) is None

    with (patch.object(yaml_runner, "run_case", wraps=yaml_runner.run_case) as runner,
          patch.object(ctx, "log", wraps=ctx.log) as log,
          patch("keywords.utils.time.sleep", wraps=time.sleep) as sleep):
        invoke(1, "gen_timestamp")
        assert len(ctx.variables["timestamp"]) == 14 and ctx.variables["timestamp"].isdigit()
        invoke(2, {"log": "stamp ${timestamp}"})
        log.assert_called_once_with("stamp " + ctx.variables["timestamp"])
        invoke(3, {"sleep": 0})
        sleep.assert_called_once_with(0)
        invoke(4, {"extract": {"name": "saved", "jsonpath": "$.flag"}})
        invoke(5, {"assert_jsonpath": {"path": "$.flag", "expected": "${saved}"}})
        invoke(6, {"set_var": {"name": "stored", "value": ["${saved}", 2]}})
        invoke(7, {"assert_gt": {"path": "$.count", "value": 1}})
        invoke(8, {"assert_status": 200})
        invoke(9, {"assert_contains": "good"})
        kw.skip_unless_base_url("unit.invalid")  # No import if the original guard matches.
        assert ctx.last_response is response and ctx.variables["saved"] is False
        assert ctx.variables["stored"][0] is False
        try:
            invoke(10, {"assert_status": 400})
        except AssertionError as exc:
            assert exc.step_index == 10
        else:
            raise AssertionError("swallowed original assertion")
        invoke(11, {"assert_lt": {"path": "$.count", "value": 3}})
        invoke(12, {"get_var": "saved"})
        assert runner.call_count == 12 and all(c.args[0] is kw for c in runner.call_args_list)
    assert "pytest" not in sys.modules and "tests.conftest" not in sys.modules


def test_native_step_in_isolated_interpreter_without_pytest():
    source = """
from tests.test_yaml_entry import _deny_test_imports, _step_probe
_deny_test_imports()
_step_probe()
print('ok')
"""
    result = _child(source, cwd=os.environ.get("TEMP", sys.base_prefix))
    assert (result.returncode, result.stdout.strip(), bool(result.stderr)) == (0, "ok", False)


def test_skip_preserves_condition_and_original_exception():
    import pytest
    from core.context import TestContext
    from keywords.utils import UtilKeywords
    kw = UtilKeywords()
    kw.ctx = TestContext({"variables": {"base_url": "https://unit.invalid"}})
    assert kw.skip_unless_base_url("unit.invalid") is None
    with pytest.raises(pytest.skip.Exception, match="other.invalid"):
        kw.skip_unless_base_url("other.invalid")


def test_step_rejects_malformed_data_before_dispatch(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from core import yaml_runner
    from core.context import TestContext
    from tests.test_yaml_cases import run_yaml_step
    ctx = TestContext({})
    kw = SimpleNamespace(ctx=ctx)
    monkeypatch.setattr(yaml_runner, "run_case", lambda *a, **k: pytest.fail("unexpected dispatch"))
    for index in (True, 0, -1, 1.0, "1", None):
        with pytest.raises((TypeError, ValueError)):
            run_yaml_step(step="gen_timestamp", index=index, kw=kw, ctx=ctx)
    cycle = []
    cycle.append(cycle)
    for bad in (None, "", 3, ["gen_timestamp"], {}, {0: None}, {"log": "ok", "sleep": 0},
                "__init__", "_extract_jsonpath", "same_model_detail", "listed_model_sample",
                "unreviewed", "run_authorized", " gen_timestamp", {"log": object()},
                {"log": {0: False}}, {"log": float("nan")}, {"log": cycle},
                "company_login", "send_chat", "fetch_chat_models", "assert_chat_reply",
                "create_chat_session", "call_all_chat_models", "skip_unless_base_url",
                "send_post", "send_put", "send_patch", "send_delete"):
        with pytest.raises((TypeError, ValueError)) as errors:
            run_yaml_step(step=bad, index=13, kw=kw, ctx=ctx)
        assert errors.value.step_index == 13
    for supplied, expected in ((kw, TestContext({})), (None, ctx), (SimpleNamespace(ctx=None), None)):
        with pytest.raises((ValueError, TypeError)):
            run_yaml_step(step="gen_timestamp", index=1, kw=supplied, ctx=expected)


def test_step_rethrows_same_error_and_restores_logger(monkeypatch):
    import pytest
    from types import SimpleNamespace
    from core import yaml_runner
    from core.logger import logger
    from core.context import TestContext
    from tests.test_yaml_cases import run_yaml_step
    ctx = TestContext({})
    kw = SimpleNamespace(ctx=ctx)
    problem = RuntimeError("synthetic")

    def fail(lib, case):
        assert lib is kw and case == {"steps": ["gen_timestamp"]}
        assert logger.disabled
        raise problem

    monkeypatch.setattr(yaml_runner, "run_case", fail)
    was_disabled = logger.disabled
    with pytest.raises(RuntimeError) as error:
        run_yaml_step(step="gen_timestamp", index=42, kw=kw, ctx=ctx)
    assert problem is error.value and error.value.step_index == 42
    assert logger.disabled is was_disabled


def _get_probe():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from core.context import TestContext
    from core.http_client import HttpClient
    from keywords.request import RequestKeywords
    from keywords.assertions import AssertKeywords
    from tests.test_yaml_cases import run_yaml_step

    class Keywords(RequestKeywords, AssertKeywords):
        pass

    for base, path in (("http://127.0.0.1:32123/fixture", ""),
                       ("https://tec.vlanddigital.com/model-hub-api/admin-api", "/login/public-key")):
        ctx = TestContext({"variables": {"base_url": base}})
        kw = Keywords()
        kw.ctx = ctx
        client = kw.client = HttpClient.__new__(HttpClient)
        client.base_url = base
        client.session = SimpleNamespace(trust_env=False)
        target = base + path
        reply = SimpleNamespace(status_code=200, content=b"{}", json=lambda: {"ok": True})

        def restricted(method, url, **opts):
            assert method == "GET" and client._build_url(url) == target
            assert opts == dict(headers=None, params=None, json=None, data=None)
            return reply

        def check_bad(step):
            try:
                run_yaml_step(step=step, index=12, kw=kw, ctx=ctx)
            except ValueError as exc:
                assert exc.step_index == 12
            else:
                raise AssertionError("unexpected GET dispatch")

        check_bad({"send_get": {"url": target}})  # Unwrapped client.
        client.request = Mock(side_effect=restricted)
        client.session.trust_env = True
        check_bad({"send_get": {"url": target}})
        client.session.trust_env = False
        for args in (target, None, {}, {"url": target, "method": "GET"},
                     {"url": 3}, {"url": target, "headers": {}}, {"url": target, "params": None},
                     {"url": target + "?x=1"}, {"url": target + "/other"}, {"url": "https://other.invalid"},
                     {"url": target, "allow_redirects": True}):
            check_bad({"send_get": args})
        for args in (None, {"url": target}, {"url": target, "method": "POST"},
                     {"url": target, "method": False}, {"method": "GET"},
                     {"url": target, "method": "GET", "data": None}):
            check_bad({"send_request": args})
        client.request.assert_not_called()
        for step in ({"send_get": {"url": "${base_url}" + path}},
                     {"send_request": {"url": path or target, "method": "GET"}}):
            assert run_yaml_step(step=step, index=1, kw=kw, ctx=ctx) is None
            assert ctx.last_response is reply
            run_yaml_step(step={"assert_status": 200}, index=2, kw=kw, ctx=ctx)
            run_yaml_step(step={"assert_jsonpath": {"path": "$.ok", "expected": True}}, index=3,
                          kw=kw, ctx=ctx)
        assert client.request.call_count == 2
    assert "pytest" not in sys.modules and "tests.conftest" not in sys.modules


def test_restricted_get_steps_only():
    source = """
from tests.test_yaml_entry import _deny_test_imports, _get_probe
_deny_test_imports()
_get_probe()
print('ok')
"""
    result = _child(source, cwd=os.environ.get("TEMP", sys.base_prefix))
    assert (result.returncode, result.stdout.strip(), bool(result.stderr)) == (0, "ok", False)
