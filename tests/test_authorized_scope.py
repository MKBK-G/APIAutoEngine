"""Offline only. Real Python entry point in a fresh process, synthetic transport and inputs."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from core import single_case as single

NAME = "API-A-O-SCOPE"
PATH = Path(__file__).resolve().parent / "testcases" / "token_readonly" / "运营端" / (NAME + ".yaml")
BATCH = "23456789-1234-4432-a123-0123456789ab"


def request():
    raw = PATH.read_bytes()
    return dict(scriptId=NAME, steps=yaml.safe_load(raw)["case"]["steps"], batchId=BATCH,
                version="e"*64, fileSha256=sha256(raw).hexdigest())


def test_no_host_no_authority(monkeypatch):
    req = request()
    monkeypatch.setenv("DSH_AUTHORIZED", "true")
    assert single.run_scoped(req)["code"] == "authorization"
    for bad in (None, True, {}, "runtime", {"approved": True}):
        assert single.run_authorized(req, runtime=bad)["code"] == "authorization"


@pytest.mark.parametrize("field", ["runtime", "environment", "role", "approved", "contextRef", "refs",
                                   "responses", "binding", "origin", "read", "provider"])
def test_no_authority_or_reader_from_request(field):
    req = request()
    req[field] = True
    assert single.run_authorized(req, runtime=lambda fn: pytest.fail())["code"] == "invalid"


@pytest.mark.parametrize("case", ["script", "version", "batch", "file", "steps", "type", "drift", "pin"])
def test_before_host(case, monkeypatch):
    req = request()
    if case == "script":
        req["scriptId"] = "API-A-O"
    elif case == "version":
        req["version"] = "C"*64
    elif case == "batch":
        req["batchId"] = "not-a-uuid"
    elif case == "file":
        req["fileSha256"] = "f"*64
    elif case == "steps":
        req["steps"][0]["send_get"]["url"] += "/more"
    elif case == "type":
        req["steps"][1]["assert_status"] = 200.0
    else:
        old = Path.read_bytes
        if case == "drift":
            raw = old(PATH) + b"\nworkbench: {approved: true}\n"
            req["fileSha256"] = sha256(raw).hexdigest()
            monkeypatch.setattr(Path, "read_bytes", lambda path: raw if path == PATH else old(path))
        else:
            monkeypatch.setattr(Path, "read_bytes", lambda path: b"{}" if path.name == "manifest_ops.json"
                                else old(path))
    result = single.run_authorized(req, runtime=lambda fn: pytest.fail("must not enter host"))
    assert result["code"] == ("blocked" if case in {"script", "drift", "pin"} else "invalid")
    assert result["passed"] == result["assertions"] == 0


# Run each case under the actual interpreter flags. The child has no route to
# a real site or settings, even if a future implementation bypasses our mocks.
_CHILD = r"""
import sys, site
sys.path[:0] = [sys.argv[1], sys.argv[2], site.getusersitepackages(), *site.getsitepackages()]
def guard(event, args):
    if event.startswith('socket.') or event in ('subprocess.Popen', 'os.system'):
        raise AssertionError('transport denied')
    if event == 'open' and isinstance(args[0], str):
        parts = args[0].replace(chr(92), '/').lower().split('/')
        if ('/apiautoengine/config/' in '/' + '/'.join(parts)
                or {'agent-session-attachments','dsh-testbench'} & set(parts)):
            raise AssertionError('private source denied')
sys.addaudithook(guard)
from tests.test_authorized_scope import _probe
_probe(sys.argv[3])
print('checked')
"""


def _probe(case):
    from contextlib import ExitStack
    from email.message import Message
    from io import BytesIO
    import logging
    import ssl
    import threading
    from unittest.mock import patch

    if case == "no_ui_root":
        sys.path.remove(sys.argv[2])
        out = single.run_authorized(request(), runtime=lambda _: pytest.fail("host accessed"))
        assert out["code"] == "authorization" and out["passed"] == 0
        return

    import runtime_inputs
    from core import model_scenes_live as live
    from core import authorized_scope as host
    assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
    req = request()
    original = req["steps"].copy()
    trace, opened, closed, host_calls, retained, secrets, executed = [], [], [], [], [], [], []
    origin = "https://scope.invalid"
    allowed = [("GET", "/login/public-key"), ("POST", "/login"), ("GET", "/account/status"),
               ("GET", "/ops/company/statistics")]
    binding = dict(scriptId=NAME, batchId=BATCH, version=req["version"], fileSha256=req["fileSha256"],
                   environment="测试环境", role="ops")
    keys = runtime_inputs.ROLES["ops"].names
    assert keys == ("DSH_TEST_OPS_ACCOUNT", "DSH_TEST_OPS_PASSWORD")
    number = {"public_error": 1, "login_error": 2, "status_error": 3, "read_error": 4}.get(case)

    class Response(BytesIO):
        def __init__(self, body, status=200):
            super().__init__(json.dumps(body).encode())
            self.status = status
            self.headers = Message()
            self.headers["Content-Type"] = "application/json"

    class Transport:
        def __init__(self, hostname, port, *, timeout, context):
            assert hostname == "scope.invalid" and port == 443 and timeout == 12
            assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
            opened.append(True)
            assert len(opened) == 1

        def set_debuglevel(self, level):
            assert level == 0

        def request(self, method, path, body, headers):
            assert not closed and len(trace) < 4
            expected_method, route = allowed[len(trace)]
            assert method == expected_method and path == "/model-hub-api/admin-api" + route
            assert ("Authorization" in headers) == (len(trace) >= 2)
            trace.append(route)
            if method == "POST":
                assert set(json.loads(body)) == {"username", "password", "code"}
                assert len(json.loads(body)["password"]) > 200
            else:
                assert body is None
            if number == len(trace):
                raise OSError("do-not-emit")

        def getresponse(self):
            n = len(trace)
            if n == 1:
                # Fresh public test material only. Exercise the established login_body helper.
                from cryptography.hazmat.primitives.asymmetric import rsa
                from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
                pub = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
                public = pub.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
                return Response(dict(code=200, data=dict(publicKey=public, algorithm="RSA-OAEP", hash="SHA-256")))
            if n == 2:
                return Response(dict(code=200, msg="操作成功", token="offline" if case != "empty_token" else ""))
            if n == 3:
                return Response(dict(code=200, data=dict(canLogin=1 if case == "numeric_status" else True)))
            body = dict(monthlyNewEntryCount=0, pendingSelfApplyCount=0, unrelated="do-not-emit")
            if case == "missing":
                del body["monthlyNewEntryCount"]
            if case == "boolean":
                body["pendingSelfApplyCount"] = False
            if case == "negative":
                body["pendingSelfApplyCount"] = -1
            if case == "overflow":
                body["monthlyNewEntryCount"] = 2**63
            return Response(dict(code=200.0 if case == "float_code" else 200, data=body),
                            302 if case == "redirect" else 200)

        def close(self):
            closed.append(True)
            if case == "close_failure":
                raise RuntimeError("do-not-emit")

    def pair():
        refs = dict(zip(keys, ("ExampleOperator", "synthetic-only"), strict=True))
        secrets.append(refs)
        return refs

    def provider(consume):
        host_calls.append(True)
        retained.append(consume)
        if case == "before":
            raise RuntimeError("do-not-emit")
        if case == "escape":
            return
        if case == "return_cleanup":
            def late():
                try:
                    yield
                finally:
                    consume(binding, origin, pair())
            late_result = late()
            next(late_result)
            return late_result
        if case in binding:
            binding[case] += "-wrong"
        if case == "extra":
            binding["approved"] = True
        if case == "incomplete_binding":
            del binding["fileSha256"]
        if case == "mutate":
            req["steps"].clear()
        target = {"wrong_site": "https://other.invalid", "plaintext": "http://scope.invalid",
                  "path": origin + "/excess", "port": origin + ":444"}.get(case, origin)
        refs = pair()
        if case == "slots":
            refs["extra"] = "do-not-emit"
        if case == "bad_account":
            refs[keys[0]] = "not-letters"
        if case == "masked":
            refs[keys[1]] = "****"
        if case == "incomplete":
            refs.pop(keys[1])
        if case == "thread":
            t = threading.Thread(target=consume, args=(binding, target, refs))
            t.start()
            t.join()
            return
        if case == "reenter":
            assert single.run_authorized(req, runtime=provider)["code"] == "authorization"
        assert consume(binding, target, refs) is None and not refs
        if case == "twice":
            consume(binding, origin, pair())
        if case == "after":
            raise RuntimeError("do-not-emit")
        if case == "return_value":
            return {"status": "passed"}

    def stub_site(path, *args, **kwargs):
        assert path.name == "engine-login.cjs"
        return "const api='https://scope.invalid/model-hub-api/admin-api/'"

    old_run = single.run_case
    def checked_step(kw, spec):
        step, = spec["steps"]
        executed.append(step)
        assert single.logger.disabled and closed == [True]
        if kw.ctx.last_response is not None:
            assert "unrelated" not in kw.ctx.last_response.body["data"]
        if case == "dispatch_failure":
            raise RuntimeError("do-not-emit")
        return old_run(kw, spec)

    with ExitStack() as stack:
        stack.enter_context(patch.object(Path, "read_text", stub_site))
        stack.enter_context(patch.object(ssl.SSLContext, "load_default_certs", lambda _: None))
        stack.enter_context(patch.object(live.auth.http.client, "HTTPSConnection", Transport))
        stack.enter_context(patch.object(single, "run_case", checked_step))
        before = (logging.root.manager.disable, single.logger.disabled)
        assert single.run_scoped(req)["code"] == "authorization" and not trace
        out = single.run_authorized(req, runtime=provider)
        assert before == (logging.root.manager.disable, single.logger.disabled)
        assert set(out) <= {"code", "status", "index", "total", "assertions", "passed", "reason"}
        assert not any(k in json.dumps(out) for k in ("do-not-emit", BATCH, "offline", "synthetic", "Example"))
        assert host_calls == [True]
        assert opened == closed and len(opened) <= 1
        # Even if an uncooperative host retains the callback and the request.
        count = len(trace)
        retained[0](binding, origin, pair())
        assert all(not x for x in secrets)
        if case == "mutate":
            req["steps"] = original
        assert single.run_authorized(req, runtime=provider)["code"] == "authorization"
        assert single.run_scoped(req)["code"] == "authorization"
        assert host_calls == [True] and len(trace) == count
        assert host._spent and single._ACTIVE.get() is None

    if case in {"success", "mutate", "reenter"}:
        assert trace == [p for _, p in allowed] and executed == original
        assert out == dict(status="passed", code="ok", passed=6, total=6, index=0, assertions=4)
    elif case in {"missing", "overflow", "negative", "boolean"}:
        assert count == 4 and out["status"] == "failed" and out["code"] == "assertion"
        assert out["index"] == (4 if case in {"missing", "overflow"} else 5)
    elif case == "dispatch_failure":
        assert count == 4 and out["code"] == "runtime" and out["passed"] == 0
    else:
        assert out["status"] == "error" and not executed
        assert out["code"] == ("blocked" if case in {"read_error", "float_code", "redirect"} else "authorization")
        expected = number or {"empty_token": 2, "numeric_status": 3, "float_code": 4, "redirect": 4,
                              "after": 4, "twice": 4, "return_value": 4, "close_failure": 4}.get(case, 0)
        assert count == expected
        if not expected:
            assert not opened


@pytest.mark.parametrize("case", [
    "success", "no_ui_root", "scriptId", "batchId", "version", "fileSha256", "environment", "role", "extra", "incomplete_binding",
    "mutate", "escape", "return_cleanup", "thread", "twice", "reenter", "return_value", "before", "after",
    "wrong_site", "plaintext", "path", "port", "slots", "bad_account", "masked", "incomplete",
    "empty_token", "numeric_status", "float_code", "redirect", "boolean", "overflow", "negative",
    "missing", "public_error", "login_error", "status_error", "read_error", "close_failure", "dispatch_failure",
])
def test_isolated_one_shot(case):
    engine = Path(__file__).resolve().parents[1]
    process = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-", str(engine),
                              str(engine.parent / "UIAutoEngine"), case],
                             cwd=os.environ.get("TEMP", sys.base_prefix), input=_CHILD, text=True,
                             capture_output=True, timeout=30, check=False)
    # Never relay even synthetic traces from the helper.
    assert (process.returncode, process.stdout.strip(), bool(process.stderr)) == (0, "checked", False)
