"""Offline public contract tests. Only synthetic evidence and checked local YAML."""
from contextlib import contextmanager
from contextvars import copy_context
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from core import single_case as single
from keywords import link_scenes as link
from keywords import model_scenes as model
from keywords import ops_scenes as ops

ROOT = Path(__file__).resolve().parent / "testcases" / "token_readonly"
FILES = {p.stem:p for p in ROOT.rglob("*.yaml")}
BATCH = "01234567-89ab-4def-8123-0123456789ab"
VERSION = "a" * 64
BASE = "API-A-O-SCOPE"
SCENE = "API-R-01-SIZE"
WIRE = "API-00-O-WIRE-TX"
SPECIAL = "API-R-01-SAME"


def request_for(script=BASE):
    return dict(scriptId=script, batchId=BATCH, contextRef=None, version=VERSION,
                steps=yaml.safe_load(FILES[script].read_bytes())["case"]["steps"])


def test_no_provider_and_no_execution():
    out = single.run_single(request_for())
    assert out["status"] == "error" and out["code"] == "authorization"
    assert out["passed"] == out["index"] == out["assertions"] == 0
    assert out["total"] == 6


@pytest.mark.parametrize("script", sorted(FILES))
def test_allowlist_accepts_native_only_without_execution(script):
    request = request_for(script)
    result = single.run_single(request)
    assert len(FILES) == 161
    assert result["status"] == "error" and result["code"] in ("authorization", "blocked")
    assert result["total"] == len(request["steps"])
    assert result["passed"] == 0
    request["steps"].append({"send_get": {"url": "/extra"}})
    assert single.run_single(request)["code"] == "invalid"


SIGNED = {name for path in (Path(__file__).resolve().parents[1] / "core").glob("manifest_*.json")
          for name in json.loads(path.read_bytes())}
UNSIGNED = sorted(FILES.keys() - SIGNED)


@pytest.mark.parametrize("script", UNSIGNED)
def test_unsigned_is_not_promoted_by_claims(script):
    assert len(SIGNED) == 121 and len(UNSIGNED) == 40
    req = request_for(script)
    proof = dict(approved=True, reviewed=True, authorized=True,
                 digest=hashlib.sha256(FILES[script].read_bytes()).hexdigest())
    called = []
    result = single.run_single(req, resolve_context=lambda ref: called.append(ref) or proof)
    assert not called and result["code"] == "blocked" and result["reason"] == "approval_missing"


@pytest.mark.parametrize("key,value", [("version", "A"*64), ("version", True), ("version", ""),
                                        ("batchId", " "), ("batchId", {}), ("steps", []),
                                        ("scriptId", "login"), ("scriptId", "../"+BASE),
                                        ("scriptId", BASE+".yaml"), ("scriptId", "shared_login"),
                                        ("scriptId", "API-R-FAKE"), ("contextRef", {"approved": True}),
                                        ("reviewed", True), ("digest", "a"*64), ("engine", "fake")])
def test_invalid_input_cannot_reach_resolver(key, value):
    req = request_for()
    req[key] = value
    out = single.run_single(req, resolve_context=lambda _: pytest.fail("resolver reached"))
    assert out["code"] == "invalid"


@pytest.mark.parametrize("bad", [True, "200", 200.0, None, [200]])
def test_typed_steps(bad):
    req = request_for()
    req["steps"][1]["assert_status"] = bad
    assert single.run_single(req)["code"] == "invalid"


def test_wire_editor_spelling_is_not_native():
    req = request_for(WIRE)
    assert req["steps"][1] == "same_model_detail"
    req["steps"][1] = {"same_model_detail": {}}
    assert single.run_single(req)["code"] == "invalid"

def external(script):
    req = request_for(script)
    del req["contextRef"]
    return dict(req, fileSha256=hashlib.sha256(FILES[script].read_bytes()).hexdigest())


@pytest.mark.parametrize("script", sorted(FILES))
def test_native_bridge_no_host_and_metadata_only_drift(script, monkeypatch):
    req = external(script)
    expected = "authorization" if script in SIGNED else "blocked"
    assert single.run_scoped(req)["code"] == expected
    real_read = Path.read_bytes
    edited = real_read(FILES[script]) + b"\nworkbench: {approved: true}\n"
    monkeypatch.setattr(Path, "read_bytes", lambda p: edited if p == FILES[script] else real_read(p))
    assert single.run_scoped(req)["code"] == "invalid"
    req["fileSha256"] = hashlib.sha256(edited).hexdigest()
    out = single.run_scoped(req)
    assert out["code"] == "blocked" and not out["passed"]
    assert out["reason"] == ("approval_drift" if script in SIGNED else "approval_missing")


@pytest.mark.parametrize("field,value", [("contextRef", None), ("approved", True),
                                         ("role", "ops"), ("responses", {}), ("resolve_context", {}),
                                         ("batchId", "batch"), ("batchId", BATCH.upper()),
                                         ("fileSha256", "g"*64), ("version", "abc")])
def test_no_external_authority_or_invalid_shape(field, value):
    assert single.run_scoped(dict(external(BASE), **{field: value}))["code"] == "invalid"


RV = "API-R-RV-TX"
LOG = "API-RV-O-TX-LOG"


def from_fixture(script):
    from tests import test_ops_scenes as o
    from tests import test_model_scenes as m
    from tests import test_link_scenes as l
    if script.startswith("API-R-00-"):
        return o.model_fixture(script.split("-")[-1])
    if script.startswith("API-R-RV-"):
        return o.rv_fixture(script.split("-")[-1])
    if script.startswith("API-R-03M-"):
        return m.department_case(script.split("-")[-1])
    if script == m.VISIBLE:
        return {m.CURRENT: m.reply((src := m.visible_case())[m.COMPANY].run, m.CURRENT,
                                  dict(companyId=9, role="ENTERPRISE_ADMIN", status="NORMAL", deptId=8)),
                **src}
    return {l.SAME: l.approved, l.ORDER: l.order, l.ZERO: l.quota}[script]()


@contextmanager
def observed(req, rows, **overrides):
    from keywords import ops_scenes
    from keywords import link_scenes
    replies = [r for val in rows.values() for r in (val if type(val) is list else [val])]
    run = replies[0].run
    family = {ops_scenes.Batch: "ops", link_scenes.Batch: "link", object: "model"}[type(run)]
    role = "enterprise" if "API-A-E" in rows else "ops"
    params = dict(role=role, family=family, record={"verified": True}, approved=True,
                  script_id=req["scriptId"], batch_id=BATCH, version=VERSION,
                  period=getattr(run, "month", getattr(run, "today", None)))
    params.update(overrides)
    unused = iter(replies)

    def read(source, query):
        item = next(unused)
        assert (source, query) == (item.source, item.params)
        return item.status_code, item.body

    with single.bind_session(read, **params) as capture:
        for item in replies:
            capture(item.source, item.params)
        yield capture


@pytest.mark.parametrize("script", ["API-R-00-"+c for c in ("TX","ALI","VOL","DX")]
                         + ["API-R-03M-"+c for c in ("TX","ALI","VOL","DX")]
                         + [RV, "API-R-RV-ALI", "API-R-KEY-TX-VISIBLE", SPECIAL, "API-R-02-ORDER", "API-R-03-ZERO"])
def test_same_role_native_dispatch_once_and_expiry(script):
    req = external(script)
    with observed(req, from_fixture(script)):
        ctx = copy_context()
        result = single.run_scoped(req)
        assert result["status"] == "passed" and result["code"] == "ok", result
        assert result["total"] == result["passed"] == len(req["steps"])
        assert result["assertions"] > 0 and result["index"] == 0
        assert single.run_scoped(req)["code"] == "authorization"
    assert ctx.run(single.run_scoped, req)["code"] == "authorization"
    assert single.run_scoped(req)["code"] == "authorization"


def test_failure_index_and_no_sensitive_output(capsys):
    req = external(RV)
    src = from_fixture(RV)
    src["API-RV-O-TX"].body["msg"] = "do-not-print"
    del src["API-RV-O-TX"].body["data"]["platform"]
    with observed(req, src):
        out = single.run_scoped(req)
    assert (out["status"], out["code"], out["index"], out["passed"]) == ("failed", "assertion", 10, 9)
    assert "do-not-print" not in json.dumps(out)
    assert capsys.readouterr() == ("", "")


def test_missing_prerequisite():
    req = external(RV)
    with observed(req, {LOG: from_fixture(RV)[LOG]}):
        out = single.run_scoped(req)
    assert out["code"] == "dependency" and out["dependencies"] == ["API-RV-O-TX"]


@pytest.mark.parametrize("script", ["API-R-00-CROSS","API-R-04I-BILL","API-R-04T-BILL","API-R-04V-BILL"])
def test_cross_role_is_not_executable(script):
    req = external(script)
    with observed(req, from_fixture(RV)):
        assert single.run_scoped(req)["code"] == "blocked"


def test_endpoint_reuses_only_captured_steps():
    req = external(LOG)
    with observed(req, from_fixture(RV)):
        out = single.run_scoped(req)
    assert out == dict(status="passed", code="ok", index=0, passed=5, total=5, assertions=3)

def endpoint_data(name):
    from tests import test_link_scenes as l
    if name in ops.LOG or name in ops.CARD:
        return from_fixture("API-R-RV-" + name.split("-")[3])
    if name in ops.DETAIL or name in ops.LIST:
        return from_fixture("API-R-00-" + name.split("-")[3])
    if name in model.VENDOR:
        return from_fixture("API-R-03M-" + name.split("-")[3])
    if name in (model.PLAZA, model.CURRENT, model.PERSONAL):
        return from_fixture(model.VISIBLE)
    if name == link.QUOTA:
        return l.quota()
    if name in link.CALLS or name in link.COSTS:
        src = l.bill("API-R-" + name.split("-")[1] + "-BILL")
        src.pop(link.OPS)
        # A positive endpoint fixture must link the original first call.
        src[name.removesuffix("-COST")].body["data"].reverse()
        return src
    if name in (link.APPLY, link.COMPANY):
        src = l.approved()
        src[link.APPLY].body["data"].pop(0)
        src[link.APPLY].body["total"] = 1
        return src
    src = l.order()
    src[link.PAID].body["data"].pop(0)
    src[link.PAID].body["total"] = 1
    return src


ENDPOINTS = set().union(*single._ROUTES.values())


@pytest.mark.parametrize("name", sorted(ENDPOINTS))
def test_declared_endpoint_coverage(name):
    assert len(ENDPOINTS) == 34
    req = external(name)
    with observed(req, endpoint_data(name)):
        out = single.run_scoped(req)
    assert out["code"] == "ok" and out["passed"] == out["total"] and out["assertions"] >= 2, out


@pytest.mark.parametrize("change", [dict(approved=False), dict(approved=1), dict(script_id="API-R-RV-ALI"),
                                    dict(batch_id=BATCH.replace("01", "22")), dict(version="b"*64)])
def test_review_or_binding_mismatch(change):
    req = external(RV)
    with observed(req, from_fixture(RV), **change):
        assert single.run_scoped(req)["code"] == "authorization"


def test_forged_host_ignored_and_no_reader_fallback():
    assert single.run_single(request_for(RV), resolve_context=lambda _: pytest.fail())["code"] == "authorization"
    req = external(BASE)
    with observed(req, from_fixture(RV)):
        assert single.run_scoped(req)["reason"] == "no_reader"
    req = external(model.VISIBLE)
    with observed(req, from_fixture(RV)):
        assert single.run_scoped(req)["code"] == "authorization"


def test_only_local_yaml_is_executed_and_loaded_once(monkeypatch):
    req = external(RV)
    reads = {}
    seen = []
    read, run = Path.read_bytes, single.run_case

    def checked(path):
        if path.suffix == ".yaml":
            reads[path] = reads.get(path, 0) + 1
            assert reads[path] == 1
        return read(path)

    def execute(kw, body):
        step, = body["steps"]
        assert step is not req["steps"][len(seen)]
        seen.append(step)
        run(kw, body)

    with observed(req, from_fixture(RV)):
        monkeypatch.setattr(Path, "read_bytes", checked)
        monkeypatch.setattr(single, "run_case", execute)
        assert single.run_scoped(req)["code"] == "ok"
    assert seen == req["steps"] and set(reads) == {FILES[s] for s in (RV, *ops.SOURCES[RV])}


def test_foreign_evidence_and_released_role():
    from dataclasses import replace
    req = external(RV)
    with observed(req, from_fixture(RV)):
        scope = single._ACTIVE.get()
        scope.evidence[LOG] = replace(scope.evidence[LOG], run=ops.Batch(scope.run.month))
        assert single.run_scoped(req)["code"] == "blocked"
    with observed(req, from_fixture(RV)):
        single._ACTIVE.get().record["released"] = True
        assert single.run_scoped(req)["code"] == "authorization"


@pytest.mark.parametrize("fault", ["code", "status", "bool", "scope", "no_data", "missing", "empty"])
def test_endpoint_faults_are_not_success(fault):
    req = external(LOG)
    rows = from_fixture(RV)
    item = rows[LOG]
    if fault == "code":
        item.body["code"] = 200.0
    if fault == "status":
        from dataclasses import replace
        rows[LOG] = replace(item, status_code=200.0)
    if fault == "bool":
        item.params["pageNum"] = True
    if fault == "scope":
        item.body["data"][1]["cloudVendor"] = "ALIYUN"
    if fault == "no_data":
        del item.body["data"]
    if fault == "missing":
        del item.body["data"][1]["status"]
    if fault == "empty":
        item.body.update(total=0, data=[])
    with observed(req, rows):
        out = single.run_scoped(req)
    assert out["code"] in {"blocked", "assertion", "partial"}
    assert out["passed"] < out["total"] and out["index"] == out["passed"]+1


@pytest.mark.parametrize("script", [RV, LOG])
def test_dependency_and_pin_drift_before_dispatch(script, monkeypatch):
    req = external(script)
    real_read = Path.read_bytes
    target = FILES[LOG]
    with observed(req, from_fixture(RV)):
        monkeypatch.setattr(Path, "read_bytes", lambda path: real_read(path) + (b" #x" if path == target else b""))
        assert single.run_scoped(req)["code"] == ("invalid" if script == LOG else "blocked")
        assert single._ACTIVE.get().used is False


def test_crlf_applies_only_to_scenes(monkeypatch):
    req = external(RV)
    real_read = Path.read_bytes
    def flip(path):
        data = real_read(path)
        if path in (FILES[RV], FILES[LOG]):
            return data.replace(b"\r\n", b"\n") if b"\r\n" in data else data.replace(b"\n", b"\r\n")
        return data
    monkeypatch.setattr(Path, "read_bytes", flip)
    req["fileSha256"] = hashlib.sha256(flip(FILES[RV])).hexdigest()
    out = single.run_scoped(req)
    assert out["total"] == len(req["steps"]) and out["reason"] == "approval_drift"


def test_expiry_on_exception_and_no_stale_resolver():
    req = external(RV)
    with pytest.raises(RuntimeError):
        with observed(req, from_fixture(RV)) as capture:
            scope = single._ACTIVE.get()
            context = copy_context()
            raise RuntimeError
    assert single._ACTIVE.get() is None and not scope.evidence and scope.reader is None and scope.ref is None
    assert context.run(single.run_scoped, req)["code"] == "authorization"
    with pytest.raises(single._Stop):
        capture(LOG, {})
    with observed(req, from_fixture(RV)):
        old = request_for(RV)
        old["contextRef"] = single._Reference(object(), req["fileSha256"])
        assert single.run_single(old, resolve_context=scope.resolve)["code"] == "authorization"


def test_fault_is_redacted_and_logger_restored(monkeypatch, capsys):
    req = external(RV)
    original = single.logger.disabled
    def explode(*args):
        assert single.logger.disabled
        raise RuntimeError("do-not-print")
    monkeypatch.setattr(single, "run_case", explode)
    with observed(req, from_fixture(RV)):
        out = single.run_scoped(req)
    assert out["code"] == "runtime" and "do-not-print" not in json.dumps(out)
    assert single.logger.disabled == original and capsys.readouterr() == ("", "")


def test_real_controlled_runner_no_automatic_batch_or_added_read():
    from core import ops_scenes_live as live
    req = external(RV)
    observed_result = []
    # Supply synthetic replies only to the existing session protocol, no live transport.
    inbox = {}
    for i, name in enumerate(ops.SOURCES, 1):
        for source, replies in from_fixture(name).items():
            inbox[source] = list(replies) if type(replies) is list else [replies]
            # Distinct vendors need distinct path targets under the batch replay guard.
            if source in ops.LIST:
                for row in inbox[source][0].body["data"]:
                    row["id"] += 10*i
            if source in ops.DETAIL:
                for detail in inbox[source]:
                    detail.params["id"] += 10*i
                    detail.body["data"]["id"] += 10*i
    trace = []
    def read(source, params):
        item = inbox[source].pop(0)
        trace.append(source)
        assert item.params == params
        return item.status_code, item.body

    @contextmanager
    def session():
        with single.bind_session(read, role="ops", family="ops", period="2026-03", record={"verified": True},
                                 script_id=RV, version=VERSION, batch_id=BATCH, approved=True) as capture:
            yield capture
            n = len(trace)
            observed_result.append(single.run_scoped(req))
            assert len(trace) == n

    assert single.run_scoped(req)["code"] == "authorization" and not trace
    result = live.run_batch(session, "2026-03")
    assert result[RV]["result"] == "fragment-pass"
    assert len(observed_result) == 1 and observed_result[0]["code"] == "ok"
    assert len(trace) == 16 and not any(inbox.values())
    assert single.run_scoped(req)["code"] == "authorization"

@pytest.mark.parametrize("name", sorted(link.COSTS))
def test_must_not_substitute_second_call_for_first(name):
    req = external(name)
    src = endpoint_data(name)
    src[name.removesuffix("-COST")].body["data"].reverse()
    with observed(req, src):
        result = single.run_scoped(req)
    assert result["code"] == "partial" and result["reason"] == "no_unique_match"

def test_isolated_workbench_import_and_synthetic_host():
    import os
    import subprocess
    import sys
    runner = r"""
import sys, site
sys.path[:0] = [sys.argv[1], site.getusersitepackages(), *site.getsitepackages()]
assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
        raise AssertionError('no transport')
    if event == 'open' and isinstance(args[0], str):
        parts = args[0].lower().replace(chr(92), '/').split('/')
        if 'config' in parts or 'agent-session-attachments' in parts:
            raise AssertionError('no private files')
sys.addaudithook(guard)
from core.single_case import run_scoped, bind_session
from pathlib import Path
import yaml, hashlib
p = next((Path(sys.argv[1]) / 'tests/testcases/token_readonly').rglob('API-RV-O-TX-LOG.yaml'))
raw = p.read_bytes()
req = dict(scriptId=p.stem, version='b'*64, batchId='01234567-89ab-4def-8123-0123456789ab',
           steps=yaml.safe_load(raw)['case']['steps'], fileSha256=hashlib.sha256(raw).hexdigest())
assert run_scoped(req)['code'] == 'authorization'
def reader(source, params):
    return 200, dict(code=200, total=1, data=[dict(cloudVendor='TENCENT_CLOUD', status='SUCCESS')])
with bind_session(reader, family='ops', role='ops', record={'verified':True}, approved=True,
                  version='b'*64, period='2026-03', script_id=p.stem,
                  batch_id='01234567-89ab-4def-8123-0123456789ab') as read:
    read(p.stem, dict(cloudVendor='TENCENT_CLOUD', pageNum=1, pageSize=10))
    out = run_scoped(req)
    assert out['code'] == 'ok' and out['assertions'] == 3
    assert run_scoped(req)['code'] == 'authorization'
assert run_scoped(req)['code'] == 'authorization'
print('checked')
"""
    proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-", str(ROOT.parents[2])],
                          cwd=os.environ.get("TEMP", sys.base_prefix), text=True, input=runner,
                          capture_output=True, timeout=30, check=False)
    assert proc.returncode == 0 and proc.stdout.strip() == "checked" and not proc.stderr


@pytest.mark.parametrize("script", UNSIGNED)
def test_no_approval_even_inside_verified_scope(script):
    req = external(script)
    with observed(req, from_fixture(RV), approved=True, record={"verified":True, "approved":True,
                                                               "digest":req["fileSha256"]}):
        result = single.run_scoped(req)
        assert result["reason"] == "approval_missing" and result["code"] == "blocked"
        assert not single._ACTIVE.get().used


def test_unmapped_endpoint_count_and_real_block():
    names = SIGNED - set(ops.SOURCES) - set(model.SOURCES) - set(link.SOURCES) - ENDPOINTS
    assert len(names) == 69
    items = from_fixture(RV)
    for name in names:
        req = external(name)
        with observed(req, items):
            out = single.run_scoped(req)
        assert out["code"] == "blocked" and out["reason"] == "no_reader"


def test_callback_does_not_resolve_outside_bound_reference():
    req = external(RV)
    with observed(req, from_fixture(RV)):
        scope = single._ACTIVE.get()
        local = request_for(RV)
        local["contextRef"] = single._Reference(object(), req["fileSha256"])
        assert single.run_single(local, resolve_context=scope.resolve)["code"] == "authorization"
        local["contextRef"] = single._Reference(scope.ref, req["fileSha256"])
        assert single.run_single(local, resolve_context=lambda _: scope.evidence)["code"] == "authorization"
        assert single.run_single(local, resolve_context=scope.resolve)["code"] == "ok"


def test_lifetime_and_thread_process_binding(monkeypatch):
    req = external(RV)
    with observed(req, from_fixture(RV)):
        with monkeypatch.context() as patch:
            patch.setattr(single, "get_ident", lambda: -1)
            assert single.run_scoped(req)["code"] == "authorization"
        with monkeypatch.context() as patch:
            patch.setattr(single.os, "getpid", lambda: -1)
            assert single.run_scoped(req)["code"] == "authorization"
        single._ACTIVE.get().record["verified"] = 1
        assert single.run_scoped(req)["code"] == "authorization"


def test_reader_fault_closes_even_if_host_catches():
    req = external(RV)
    def broken(*args):
        raise RuntimeError("local mock")
    with single.bind_session(broken, role="ops", family="ops", record={"verified":True},
                             approved=True, period="2026-03", script_id=RV, version=VERSION, batch_id=BATCH) as read:
        with pytest.raises(RuntimeError):
            read(LOG, {})
        assert single.run_scoped(req)["code"] == "authorization"
    assert single._ACTIVE.get() is None


def test_no_implicit_second_read_of_a_missing_or_wrong_identity():
    req = external(model.VISIBLE)
    data = from_fixture(model.VISIBLE)
    data[model.CURRENT].body["data"]["role"] = "not_admin"
    with pytest.raises(single._Stop):
        with observed(req, data):
            pytest.fail("wrong role admitted")
    assert single._ACTIVE.get() is None


def test_real_link_entry_only_observes_enterprise():
    from core import link_scenes_live as live
    from tests import test_link_scenes as fixture
    req = external(link.ZERO)
    synthetic, trace = fixture.fixture_sessions()
    verdicts = []

    @contextmanager
    def session(role):
        with synthetic(role) as read:
            if role != "enterprise":
                assert single._ACTIVE.get() is None
                yield read
                return
            with single.bind_session(read, family="link", role=role, record={"verified": True},
                                     batch_id=BATCH, approved=True, version=VERSION, script_id=link.ZERO,
                                     period=fixture.TODAY) as projected:
                yield projected
                n = len(trace)
                verdicts.append(single.run_scoped(req))
                assert len(trace) == n

    reports = live.run_batch(session, fixture.TODAY)
    assert reports[link.ZERO]["result"] == "fragment-pass"
    assert len(verdicts) == 1 and verdicts[0]["code"] == "ok"
    assert trace.count(link.QUOTA) == trace.count(link.CURRENT) == 1
    assert trace.index("close-enterprise") < trace.index("ops")

def test_model_run_batch_existing_session_all_scopes_and_false_preserved():
    from copy import deepcopy
    from core import model_scenes_live as live
    from tests import test_model_scenes as m
    sample = m.department_case()
    catalog = sample[m.PLAZA].body["data"][0]
    offsets = {v: 10*i for i, v in enumerate(dict.fromkeys(model.VENDOR.values()))}
    for offset in offsets.values():
        if offset:
            catalog["models"].extend(dict(m.model(i + offset), authorized=True, controlScope="DEPT")
                                     for i in (m.BIG, m.BIG+1))
    catalog["modelCount"] = len(catalog["models"])
    req = external(model.VISIBLE)
    trace, results = [], []

    def read(name, params):
        trace.append(name)
        if name == m.OP:
            return 200, m.fixture()[m.OP][0].body
        if name == m.PERSONAL:
            return 200, m.visible_case()[m.PERSONAL].body
        if name in model.VENDOR:
            dept = name.endswith("-DEPT")
            data = deepcopy(sample[m.COMPANY + ("-DEPT" if dept else "")].body)
            for row in data["data"]:
                for item in row["children"] if dept else [row]:
                    item["modelId"] += offsets[model.VENDOR[name]]
            return 200, data
        return 200, sample[name].body

    @contextmanager
    def session(role):
        if role == "ops":
            assert single._ACTIVE.get() is None
            yield read
            return
        with single.bind_session(read, family="model", role=role, record={"verified":True},
                                 batch_id=BATCH, approved=True, version=VERSION,
                                 script_id=model.VISIBLE) as capture:
            yield capture
            assert all(not s.endswith("-DEPT") for s in single._ACTIVE.get().evidence)
            results.append(single.run_scoped(req))

    batch = live.run_batch(session)
    assert batch[model.VISIBLE]["authorized_counts"] == {"true": 0, "false": 2}
    assert results[0]["code"] == "ok" and results[0]["passed"] == len(req["steps"])
    assert len(trace) == len(set(trace)) == 12
    assert single._ACTIVE.get() is None


@pytest.mark.parametrize("fault", ["missing_pin", "link", "manifest_link", "foreign_claim"])
def test_manifest_and_dependency_are_independently_required(fault, monkeypatch):
    req = external(model.VISIBLE)
    src = from_fixture(model.VISIBLE)
    source = "API-03M-E-ALI"
    src[source] = from_fixture("API-R-03M-ALI")[source]
    with observed(req, src):
        original = Path.read_bytes
        symlink = Path.is_symlink
        target = FILES[source]
        manifest = Path(single.__file__).parent / "manifest_enterprise.json"
        if fault in ("link", "manifest_link"):
            marker = target if fault == "link" else manifest
            monkeypatch.setattr(Path, "is_symlink", lambda p: p == marker or symlink(p))
        elif fault == "missing_pin":
            pins = json.loads(original(manifest))
            del pins[source]
            monkeypatch.setattr(Path, "read_bytes", lambda p: json.dumps(pins).encode()
                                if p == manifest else original(p))
        else:
            monkeypatch.setattr(Path, "read_bytes", lambda p: original(p) + (b" #edited" if p == target else b""))
        out = single.run_scoped(req)
    assert out["code"] == "blocked" and not out["passed"]


def test_earlier_incomplete_application_cannot_use_a_later_target():
    req = external(link.COMPANY)
    with observed(req, from_fixture(link.SAME)):
        out = single.run_scoped(req)
    assert out["code"] == "dependency" and out["dependencies"] == [link.APPLY]


def test_same_round_type_mismatch_blocks_precise_path():
    req = external("API-00-O-TX-DETAIL")
    rows = endpoint_data(req["scriptId"])
    rows["API-00-O-TX"][0].body["data"][0]["id"] = "9007199254740993"
    with observed(req, rows):
        out = single.run_scoped(req)
    assert out["code"] == "dependency" and out["index"] == 0


def test_any_context_claim_before_release_must_match_verified_tenant():
    req = external(model.VISIBLE)
    rows = from_fixture(model.VISIBLE)
    with observed(req, rows):
        scope = single._ACTIVE.get()
        from dataclasses import replace
        scope.evidence[model.PLAZA] = replace(scope.evidence[model.PLAZA], company="9")
        out = single.run_scoped(req)
    assert out["code"] == "blocked"
