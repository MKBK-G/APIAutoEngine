"""Unified entry for generic YAML and the separately approved token_readonly catalog.

Importing this module requires neither pytest nor a configured fixture. Only
the generic root templates may use the unrestricted keyword library.
"""
import math
from pathlib import Path
import re


CASE_DIR = Path(__file__).resolve().parent / "testcases"
_GENERIC = frozenset({
    "assert_status", "assert_jsonpath", "assert_contains", "assert_gt", "assert_lt",
    "extract", "gen_timestamp", "set_var", "get_var", "log", "sleep", "send_get", "send_request",
})


def _native(value, depth=0):
    if depth > 64:
        return False
    if type(value) is dict:
        return all(type(k) is str and _native(v, depth + 1) for k, v in value.items())
    if type(value) is list:
        return all(_native(v, depth + 1) for v in value)
    return (value is None or type(value) in (bool, int, str)
            or (type(value) is float and math.isfinite(value)))


def _check_get(name, args, kw, ctx):
    keys = {"url"} if name == "send_get" else {"method", "url"}
    if (type(args) is not dict or args.keys() != keys or args.get("method", "GET") != "GET"
            or type(args["url"]) is not str or not args["url"].strip()):
        raise ValueError("invalid GET arguments")
    # Only use the host's installed restriction. Never create a client or unwrap it.
    client = kw.client
    if not callable(vars(client).get("request")) or client.session.trust_env is not False:
        raise ValueError("restricted host client required")
    url = ctx.resolve(args["url"])
    base = client.base_url
    if base == "https://tec.vlanddigital.com/model-hub-api/admin-api":
        target = base + "/login/public-key"
    elif re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/fixture", base):
        target = base
    else:
        raise ValueError("unapproved target")
    if type(url) is not str or client._build_url(url) != target:
        raise ValueError("target mismatch")


def run_yaml_step(*, step, index, kw, ctx):
    """Execute one pre-authorized generic step in the host's shared context."""
    from core.logger import logger
    from core.yaml_runner import run_case

    if type(index) is not int or index < 1:
        raise ValueError("expected a positive step index")
    disabled = logger.disabled
    logger.disabled = True
    try:
        if type(step) is str:
            name, args = step, None
        elif type(step) is dict and len(step) == 1:
            name, args = next(iter(step.items()))
        else:
            raise ValueError("expected one native step")
        if not __debug__ or type(name) is not str or name not in _GENERIC or not _native(args):
            raise ValueError("unsupported generic step")
        if ctx is None or getattr(kw, "ctx", None) is not ctx:
            raise ValueError("context mismatch")
        if name in ("send_get", "send_request"):
            _check_get(name, args, kw, ctx)
        run_case(kw, {"steps": [step]})
    except Exception as error:
        error.step_index = index
        raise
    finally:
        logger.disabled = disabled


def run_scoped(request):
    """Use the original local-snapshot and active-scope checks, without logging in."""
    from core import single_case
    return single_case.run_scoped(request)


def run_authorized(request, *, runtime):
    """The trusted host supplies the one-shot capability outside request JSON."""
    from core import single_case
    return single_case.run_authorized(request, runtime=runtime)


def _project_files(selection):
    from core.single_case import _ROOT, _catalog

    catalog = _catalog()
    names = sorted(catalog) if selection == "all" else [selection]
    if not names or any(name not in catalog for name in names):
        raise ValueError("unknown ID")
    # Selection uses the same trusted ID -> relative directory mapping as execution.
    paths = [_ROOT / catalog[name][0] / (name + ".yaml") for name in names]
    if any(not p.is_file() or p.resolve(strict=True) != p for p in paths):
        raise ValueError("missing or redirected template")
    return paths


def pytest_generate_tests(metafunc):
    if metafunc.function is not test_yaml_case:
        return
    selected = metafunc.config.getoption("token_readonly", default=None)
    if selected is None:
        from core.yaml_runner import discover_cases
        files = discover_cases(str(CASE_DIR))  # Retain the original non-recursive discovery.
    else:
        import pytest
        if len(selected) != 1 or not selected[0]:
            raise pytest.UsageError("--token-readonly requires exactly one ID or all")
        if not metafunc.config.getoption("collectonly"):
            raise pytest.UsageError("use --collect-only for project IDs and the trusted host for execution")
        try:
            files = _project_files(selected[0])
        except Exception:
            raise pytest.UsageError("invalid token_readonly ID or unavailable catalog") from None
    metafunc.parametrize("case_file", files, ids=[Path(p).stem for p in files])


def test_yaml_case(kw, case_file):
    """Preserve the generic template runner without ever feeding it a protected file."""
    from core.yaml_runner import load_case, run_case

    path = Path(case_file)
    if (path.parent != CASE_DIR or path.suffix.lower() not in (".yaml", ".yml")
            or path.resolve(strict=True) != path):
        raise ValueError("generic runner only accepts direct root templates")
    run_case(kw, load_case(case_file))
