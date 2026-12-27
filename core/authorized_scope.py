"""A single synchronous, host-authorized operations statistics read per isolated worker."""
from importlib.util import find_spec
import inspect
import logging
import os
from pathlib import Path
import re
import sys
from threading import Lock, get_ident
from urllib.parse import urlsplit


class Denied(Exception):
    """No active authorization or authentication was not verified."""


class Unavailable(Exception):
    """The sole statistics read did not produce a usable response."""


_CLAIM = Lock()
_spent = False
_OWNER = os.getpid()
_NAME = "API-A-O-SCOPE"
_PATH = "/ops/company/statistics"


def _permit(condition):
    if not condition:
        raise Denied()


def _claim(runtime):
    # No reset, registry, environment flag or retained reference to the host.
    global _spent
    _permit(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and os.getpid() == _OWNER and callable(runtime))
    for test in (inspect.isgeneratorfunction, inspect.isasyncgenfunction, inspect.iscoroutinefunction):
        _permit(not test(runtime) and not test(runtime.__call__))
    with _CLAIM:
        _permit(not _spent)
        _spent = True


def _station(origin, live):
    _permit(type(origin) is str and re.fullmatch(r"https://[a-z0-9.-]+(?::[1-9][0-9]{0,4})?", origin))
    url = urlsplit(origin)
    _permit(url.hostname and url.port != 443)
    # The fixed engine login source is independent of the host's portal/SMK-01 check.
    return live.approved_site(origin)


def _input_module():
    # Verify the sibling engine file before importing it and again after loading.
    root = Path(__file__).resolve().parents[2] / "UIAutoEngine"
    spec = find_spec("runtime_inputs")
    _permit(spec and spec.origin and Path(spec.origin).resolve() == root / "runtime_inputs.py")
    import runtime_inputs
    _permit(Path(runtime_inputs.__file__).resolve() == root / "runtime_inputs.py"
            and runtime_inputs.ROLES["ops"].names == ("DSH_TEST_OPS_ACCOUNT", "DSH_TEST_OPS_PASSWORD"))
    return runtime_inputs


def _read(origin, refs, runtime_inputs, live):
    _permit(type(refs) is dict and all(type(k) is str for k in refs)
            and refs.keys() == set(runtime_inputs.ROLES["ops"].names))
    site = _station(origin, live)
    record = {"requests": []}
    connection = bearer = None

    def login(account, password):
        nonlocal connection, bearer
        _permit(connection is None)
        connection = live.auth.connect(site)
        key = live.auth.call(connection, record, "public")
        bearer = live.auth.call(connection, record, "login", live.login_body(key, (account, password)))

    try:
        runtime_inputs.use_runtime("ops", refs, login, environment="测试环境")
        _permit(connection is not None and bearer)
        state = live.auth.call(connection, record, "status", token=bearer)
        _permit(type(state) is dict and state.get("canLogin") is True)
        try:
            reply = live.metadata_request(connection, record, _NAME, None, bearer)
        except Exception:
            raise Unavailable() from None
        _permit([step["step"] for step in record["requests"]] == ["public", "login", "status", _NAME])
        return reply
    finally:
        bearer = None
        record.clear()
        if connection is not None:
            connection.close()


def _consume(runtime, expected, first_step):
    """No generic URL, out-of-process input, second login, batch or metadata fallback."""
    from core import scope_supplement_live as auth
    _permit(expected["scriptId"] == _NAME and expected["role"] == "ops"
            and expected["environment"] == "测试环境")
    _permit(first_step == {"send_get": {"url": "${base_url}/admin-api" + _PATH,
                                        "headers": {"Authorization": "Bearer ${session_token}"}}})
    _claim(runtime)
    from core import model_scenes_live as live
    _permit(live.ROLE == _NAME and live.ROUTES[_NAME] ==
            ("GET", _PATH, "monthlyNewEntryCount pendingSelfApplyCount"))
    _permit(live.PREFIX == auth.PREFIX == "/model-hub-api/admin-api")
    _permit([auth.ROUTES[k] for k in ("public", "login", "status")] ==
            [("GET", "/login/public-key"), ("POST", "/login"), ("GET", "/account/status")])
    runtime_inputs = _input_module()
    owner = (os.getpid(), get_ident())
    called = rejected = unavailable = False
    reply = None

    def consume(binding, origin, refs):
        nonlocal called, rejected, unavailable, reply
        try:
            if (called or rejected or expected is None or
                    owner != (os.getpid(), get_ident())):
                rejected = True
                return
            called = True
            _permit(type(binding) is dict and all(type(k) is str and type(v) is str
                                                   for k, v in binding.items())
                    and binding == expected)
            reply = _read(origin, refs, runtime_inputs, live)
        except Unavailable:
            unavailable = True
        except Exception:
            rejected = True
        finally:
            if type(refs) is dict:
                refs.clear()

    previous = logging.root.manager.disable
    logging.disable(sys.maxsize)
    try:
        try:
            result = runtime(consume)
        except Exception:
            raise Denied() from None
        finally:
            # Expire before inspecting/closing the provider result. Even a generator
            # finalizer must not be able to start the login after runtime returns.
            expected = None
        if inspect.iscoroutine(result) or inspect.isgenerator(result):
            result.close()
        _permit(result is None and called and not rejected)
        if unavailable:
            raise Unavailable()
        _permit(reply is not None)
        captured, reply = reply, None
        return captured
    finally:
        if reply is not None:
            reply[1].clear()
            reply = None
        logging.disable(previous)
