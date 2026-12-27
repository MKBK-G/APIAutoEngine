"""Synchronous, single-role observer of already authorized in-process reads.

No caller-supplied transports, responses or authority in the JSON entry point.
Only run_authorized can consume the trusted host's one-shot operations capability.
"""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
from threading import get_ident, RLock
from uuid import UUID

import yaml

from core.context import TestContext
from core.logger import logger
from core.yaml_runner import run_case
from keywords.assertions import AssertKeywords
from keywords.model_wire import VENDORS, list_filter
from keywords.variables import VariableKeywords

from keywords import link_scenes as link
from keywords import model_scenes as model
from keywords import ops_scenes as ops
from core.live import check_link
from core.scope_supplement import Blocked, identifier

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent / "tests" / "testcases" / "token_readonly"
_ENDPOINT = {"ops": ("运营端", 36), "enterprise": ("企业端", 44), "government": ("政府端", 23)}
_SPECIAL = {"model": (model.SOURCES, model.ModelAssertions),
            "ops": (ops.SOURCES, ops.OpsAssertions), "link": (link.SOURCES, link.LinkAssertions)}
_CROSS = {model.CROSS, *link.BILL}
_SMOKE = {"SMK-01", "SMK-02-1", "SMK-02-2", "SMK-02-3", *(f"SMK-{i:02}" for i in range(3, 21))}
_ORDINARY = {"API-R-" + suffix for suffix in (
    "01-SIZE 02-REJECT 03-UNLIMITED 04I-FILTER 04S-TIME 05-EMPTY 05-PERIOD 05-SCOPE "
    "06-EMPTY 06-STATE A-O KEY-TX RE-EMPTY RE-MONTH").split()}
_WIRE = {"API-00-O-WIRE-" + suffix: value for suffix, value in VENDORS.items()}
_UNPINNED = {**dict.fromkeys(_SMOKE, "冒烟场景"), **dict.fromkeys(_ORDINARY, "回归场景"),
             **dict.fromkeys(_WIRE, "运营端/独立详情")}
_STATS = "API-A-O-SCOPE"
_FIELDS = {"scriptId", "version", "steps", "batchId"}
_HEX = re.compile("[0-9a-f]{64}")
_ACTIVE = ContextVar("single_case_active", default=None)
_LOG_LOCK = RLock()


class _Stop(Exception):
    def __init__(self, code, reason, missing=()):
        self.code, self.reason, self.missing = code, reason, missing


def _require(ok, code="blocked", reason="scope_mismatch"):
    if not ok:
        raise _Stop(code, reason)


def _same(value, expected):
    if type(value) is not type(expected):
        return False
    if type(value) is list:
        return len(value) == len(expected) and all(_same(a, b) for a, b in zip(value, expected))
    if type(value) is dict:
        return (all(type(k) is str for k in value) and value.keys() == expected.keys()
                and all(_same(value[k], v) for k, v in expected.items()))
    return type(value) in (str, int, float, bool, type(None)) and value == expected


def _read(path):
    # Path components come only from the fixed catalog. Refuse links, including junctions.
    root = _HERE.parent
    path.relative_to(root)
    for node in (path, *path.parents):
        _require(not node.is_symlink() and not node.is_junction(), reason="unsafe_path")
        if node == root:
            break
    _require(path.is_file() and path.resolve(strict=True) == path, reason="source_missing")
    return path.read_bytes()


def _catalog(*, scope_only=False):
    # No hashes are generated from YAML or supplied by the host. Missing pins fail closed.
    entries = {name: (group, None, None) for name, group in _UNPINNED.items()}
    groups = [(key, False) for key in _ENDPOINT] + [(key, True) for key in _SPECIAL]
    if scope_only:
        groups = [("ops", False)]
    for family, special in groups:
        group, count = ("回归场景", 6) if special else _ENDPOINT[family]
        filename = "manifest_" + family + ("_scenes" if special else "") + ".json"
        pins = json.loads(_read(_HERE / filename))
        _require(type(pins) is dict and len(pins) == count, reason="approval_missing")
        if special:
            _require(pins.keys() == _SPECIAL[family][0].keys(), reason="approval_missing")
        for name, pin in pins.items():
            _require(re.fullmatch(r"API-[A-Z0-9-]+", name) and name not in entries and
                     type(pin) is str and _HEX.fullmatch(pin), reason="approval_missing")
            entries[name] = (group, pin, family if special else None)
    return entries


def _load(name, catalog, specs, *, request=None, progress=None):
    if name in specs:
        return
    group, pin, family = catalog[name]
    raw = _read(_ROOT / group / (name + ".yaml"))
    if request is not None and request["contextRef"] is not None:
        _require(hashlib.sha256(raw).hexdigest() == request["contextRef"].sha, "invalid", "file_changed")
    if pin is not None:
        checked = raw.replace(b"\r\n", b"\n") if family else raw
        _require(hashlib.sha256(checked).hexdigest() == pin, reason="approval_drift")
    spec = yaml.safe_load(raw)
    case, meta = spec["case"], spec["contract"]
    steps = case["steps"]
    _require(meta["编号"] == name and case["name"].startswith(name + "｜")
             and type(steps) is list and steps, reason="invalid_plan")
    if name in _WIRE:
        _require(_same(steps, [{"listed_model_sample": list_filter(_WIRE[name])}, "same_model_detail"]),
                 reason="invalid_plan")
    else:
        _require(meta["模块"] == group, reason="invalid_plan")
    if request is not None:
        progress["total"] = len(steps)
        _require(_same(request["steps"], steps), "invalid", "snapshot_mismatch")
    _require(pin is not None, reason="approval_missing")
    specs[name] = spec
    if family:
        _require(tuple(meta["前序"]) == _SPECIAL[family][0][name], reason="invalid_plan")
        start = 1
        for span in meta["复用区间"]:
            _require(span["起"] == start and start <= span["止"] <= len(steps), reason="invalid_plan")
            start = span["止"] + 1
        _require(start == len(steps)+1 and [s["来源"] for s in meta["复用区间"]] == meta["前序"],
                 reason="invalid_plan")
    for dep in meta["前序"]:
        _require(dep in catalog and catalog[dep][2] is None, reason="invalid_plan")
        _load(dep, catalog, specs)


# Actual same-role routes observed at the three batch readers. No login, cross-role
# bill, government, or arbitrary URL is dispatchable. The ops role check is internal.
_ROUTES = {
    ("model", "enterprise"): {model.CURRENT, model.PLAZA, model.PERSONAL, *model.VENDOR},
    ("ops", "ops"): {*ops.LIST, *ops.DETAIL, *ops.LOG, *ops.CARD},
    ("link", "ops"): {link.APPLY, link.COMPANY, link.PAID, link.DETAIL},
    ("link", "enterprise"): {link.CURRENT, link.QUOTA, *link.CALLS, *link.COSTS},
}


def _route(name, family):
    if name in _CROSS:
        raise _Stop("blocked", "cross_role")
    if family:
        return family, ("enterprise" if family == "model" or name == link.ZERO else "ops")
    # The link session strips deptId. Only the model session can attest API-A-E itself.
    for route, names in _ROUTES.items():
        if name in names:
            return route
    raise _Stop("blocked", "no_reader")


def _observed_sources(route, name):
    """Keep only projections for this script, including independent scope checks."""
    family, role = route
    if name in _CROSS:
        return set()
    if name in _SPECIAL[family][0]:
        needed = set(_SPECIAL[family][0][name])
        if family == "model":
            # The original model assertion rejects contradictory claims from other vendors.
            needed.update(s for s in model.VENDOR if not s.endswith("-DEPT"))
    elif name in _ROUTES[route]:
        needed = {name}
        if name in ops.DETAIL or name in link.COSTS or name.endswith("-DEPT"):
            needed.add(name.rsplit("-", 1)[0])
        elif name in (link.COMPANY, link.DETAIL):
            needed.add(link.APPLY if name == link.COMPANY else link.PAID)
    else:
        return set()
    if role == "enterprise":
        needed.add(model.CURRENT)
    return needed & _ROUTES[route]


class _Scope:
    """One trusted reader, one script, one synchronous invocation. No durable handle."""
    def __init__(self, read, *, family, role, record, script_id, batch_id, version, approved, period):
        self.route = (family, role)
        self.binding = (script_id, batch_id, version)
        self.owner = (os.getpid(), get_ident())
        self.approved = approved is True
        self.needed = _observed_sources(self.route, script_id) if self.approved else set()
        self.reader, self.record = read, record
        self.run = ops.Batch(period) if family == "ops" else link.Batch(period) if family == "link" else object()
        self.evidence = {}
        self.ref = object()
        self.open, self.used, self.busy = True, False, False
        self.company = None

    def current(self):
        return (self.open and _ACTIVE.get() is self and self.owner == (os.getpid(), get_ident())
                and "released" not in self.record and not self.busy)

    def read(self, name, params):
        # Pass through only the host's existing call. No fetching from run_scoped.
        _require(self.current())
        self.busy = True
        try:
            _require(name in _ROUTES[self.route])
            _require(self.record.get("verified") is True or name == model.CURRENT)
            query = deepcopy(params)
            status, body = self.reader(name, params)
            _require(self.record.get("verified") is True and "released" not in self.record)
            if name == model.CURRENT:
                _require(query is None and _same(status, 200) and _same(body.get("code"), 200))
                who = body["data"]
                _require(who.get("role") == "ENTERPRISE_ADMIN" and who.get("status") == "NORMAL")
                self.company = who["companyId"]
                identifier(self.company, Counter())
            _require(self.route[1] == "ops" or self.company is not None)
            if name not in self.needed or self.used:
                return status, body
            # Readers already return whitelisted projections. Never hold any raw transport.
            item = model.Reply(self.run, name, query, self.company, status, deepcopy(body))
            if name in ops.LIST or name in ops.DETAIL:
                self.evidence.setdefault(name, []).append(item)
            else:
                _require(name not in self.evidence)
                self.evidence[name] = item
            return status, body
        except BaseException:
            self.open = False
            self.evidence.clear()
            raise
        finally:
            self.busy = False

    def resolve(self, ref):
        _require(self.current() and self.approved and not self.used and ref is self.ref
                 and self.record.get("verified") is True, "authorization", "inactive_session")
        self.used = True
        return self.evidence

    def close(self):
        self.open = False
        self.evidence.clear()
        self.needed.clear()
        self.company = self.ref = self.reader = self.run = self.record = self.binding = None


@contextmanager
def bind_session(read, *, family, role, record, script_id, version, batch_id, approved, period=None):
    """Trusted host only. Wrap one existing single-role projected reader until its session exits."""
    _require(_ACTIVE.get() is None and (family, role) in _ROUTES and callable(read)
             and type(record) is dict and "released" not in record, "authorization", "invalid_session")
    scope = _Scope(read, family=family, role=role, record=record, script_id=script_id, version=version,
                   batch_id=batch_id, approved=approved, period=period)
    token = _ACTIVE.set(scope)
    try:
        yield scope.read
    finally:
        scope.close()
        _ACTIVE.reset(token)


class _Captured(AssertKeywords, VariableKeywords):
    """Only a proof of the declared request. No client or send capability."""
    def __init__(self, scope):
        self.ctx = TestContext({})
        if scope.route[0] == "ops":
            self.ctx.variables["month"] = scope.run.month

    def send_get(self, url, headers, params=None):
        path_id = url.rsplit("/", 1)[-1]
        if self.item.source in ops.DETAIL or self.item.source == link.COMPANY:
            key = "applied_company" if self.item.source == link.COMPANY else "model_" + self.item.source.split("-")[3]
            target = self.ctx.get_var(key)
            _require(type(target) is int and path_id == str(target))
            params = {"id": target}
        self._bind(params)

    def send_post(self, url, headers, json):
        self._bind(json)

    def _bind(self, params):
        _require(_same(self.item.params, params), reason="request_scope")
        self.ctx.last_response = self.item

    def assert_status(self, expected):
        assert type(self.item.status_code) is int
        super().assert_status(expected)

    def assert_jsonpath(self, path, expected):
        assert type(self._extract_jsonpath(path)) is type(expected)
        super().assert_jsonpath(path, expected)

    def assert_gt(self, path, value):
        actual = self._extract_jsonpath(path)
        assert type(actual) is int
        if self.item.source == _STATS:
            assert actual < 2**63
        super().assert_gt(path, value)

    def check_data(self, meta):
        data = self.ctx.get_var("observed")
        if meta["响应"] == "object":
            rows = [data]
        else:
            assert type(data) is list
            rows = data
        filters = self.item.params or {}
        if meta["响应"] == "page":
            total = self.item.body.get("total")
            assert type(total) is int and total >= 0 and filters["pageNum"] == 1
            assert len(rows) == min(total, filters["pageSize"])
        _require(rows, "partial", "empty_sample")
        for row in rows:
            assert type(row) is dict and row
            assert all(row.get(k) not in (None, "") for k in meta["必核字段"])
            for field in ("cloudVendor", "status", "auditStatus", "callStatus", "modelType", "capability"):
                if field in filters and (meta["响应"] == "page" or field in row):
                    assert _same(row.get(field), filters[field])
            for field in ("authorized", "connected", "enterpriseEnabled", "assignedPointsQuotaUnlimited"):
                if field in meta["必核字段"]:
                    assert type(row[field]) is bool
        if meta["响应"] == "history":
            expected = {"rechargeRecordId": "order", "submissionSequence": "order_sequence",
                        "companyId": "order_company", "rechargeAmount": "amount", "convertedPoints": "points"}
            matched = [row for row in rows if all(_same(row.get(k), self.ctx.get_var(expected[k]))
                       for k in ("rechargeRecordId", "submissionSequence"))]
            assert len(matched) == 1 and matched[0]["status"] == "CONFIRMED"
            for key, var in expected.items():
                value = self.ctx.get_var(var)
                assert type(matched[0][key]) is type(value) and matched[0][key] == value
        if self.item.source in link.CALLS or self.item.source in link.COSTS:
            calls = [r["callId"] for r in rows]
            assert all(type(call) is str and call.strip() for call in calls)
            assert len(set(calls)) == len(calls)
        if self.item.source in link.COSTS:
            target = self.ctx.get_var("call_" + self.item.source.split("-")[1][-1])
            _require(type(target) is str and target and sum(_same(r["callId"], target) for r in rows) == 1,
                     "partial", "no_unique_match")


def _step(kw, name, step, stat, meta=None):
    verb = next(iter(step))
    if name == model.VISIBLE and verb == "extract":
        kw.extract_personal(step, run_case)
    else:
        run_case(kw, {"steps": [step]})
        if verb == "extract":
            key = step[verb]["name"]
            value = kw.ctx.get_var(key)
            _require(value is not None and value != "", "partial", "empty_extraction")
            if meta is not None:
                if key == "observed":
                    kw.check_data(meta)
                else:
                    check_link(key, value)
    stat["passed"] += 1
    if verb.startswith("assert_"):
        stat["assertions"] += 1


def _endpoint(kw, name, specs, evidence, stat):
    spec = specs[name]
    meta = spec["contract"]
    for source in meta["前序"]:
        try:
            if source == model.CURRENT:
                # Identity was checked by the reader. The link projection omits deptId.
                continue
            _endpoint(kw, source, specs, evidence, _counters())
        except (AssertionError, Blocked, _Stop, TypeError, KeyError):
            raise _Stop("dependency", "invalid_prerequisite", [source]) from None
    items = evidence[name]
    kw.item = items[0] if type(items) is list else items
    for pos, step in enumerate(spec["case"]["steps"], 1):
        stat["index"] = pos
        _step(kw, name, step, stat, meta)


def _dispatch(scope, name, specs, family, stat):
    spec, evidence = specs[name], scope.evidence
    required = list(spec["contract"]["前序"]) if family else list(specs)
    if scope.route[1] == "enterprise" and model.CURRENT not in required:
        required.insert(0, model.CURRENT)
    missing = [s for s in required if not evidence.get(s)]
    if missing:
        raise _Stop("dependency", "missing_source", missing)
    for source, values in evidence.items():
        for item in values if type(values) is list else (values,):
            _require(type(item) is model.Reply and item.source == source and item.run is scope.run
                     and _same(item.company, scope.company))
    if scope.route[1] == "enterprise":
        identity = evidence[model.CURRENT]
        _require(identity.params is None and _same(identity.status_code, 200)
                 and _same(identity.body.get("code"), 200) and scope.company is not None,
                 "authorization", "identity")
    info = {}
    kw = None
    try:
        if family:
            kw = _SPECIAL[family][1](name, evidence, info)
            for span in spec["contract"]["复用区间"]:
                stat["index"] = span["起"]
                kw.bind(span["来源"])
                for pos in range(span["起"], span["止"] + 1):
                    stat["index"] = pos
                    _step(kw, name, spec["case"]["steps"][pos-1], stat)
            _require(info.get("strict_int64") is not False, "partial", "type_difference")
        else:
            kw = _Captured(scope)
            _endpoint(kw, name, specs, evidence, stat)
    finally:
        if kw is not None:
            kw.ctx.last_response = None
            kw.ctx.variables.clear()
        info.clear()


def _counters():
    return dict(index=0, passed=0, total=0, assertions=0)


@dataclass(frozen=True, repr=False)
class _Reference:
    key: object
    sha: str


def _checked_plan(request, stat, *, scope_only=False):
    _require(__debug__, reason="optimized")
    extra = "contextRef"
    _require(type(request) is dict and all(type(k) is str for k in request)
             and request.keys() == _FIELDS | {extra}, "invalid", "shape")
    name, batch, version = (request[k] for k in ("scriptId", "batchId", "version"))
    _require(type(name) is str and type(version) is str and _HEX.fullmatch(version)
             and type(batch) is str and re.fullmatch(r"[a-f0-9-]{36}", batch)
             and len(batch.replace("-", "")) == 32 and str(UUID(batch)) == batch and UUID(batch).int
             and type(request["steps"]) is list and request["steps"], "invalid", "format")
    ref = request[extra]
    _require(ref is None or type(ref) is _Reference, "invalid", "reference")
    if scope_only:
        _require(name == _STATS, reason="unsupported_script")
    catalog, specs = _catalog(scope_only=scope_only), {}
    _require(name in catalog, "invalid", "unknown_case")
    _load(name, catalog, specs, request=request, progress=stat)
    family = catalog[name][2]
    return name, batch, version, ref, catalog, specs, family


def _dispatch_quietly(scope, name, specs, family, stat):
    with _LOG_LOCK:
        disabled = logger.disabled
        logger.disabled = True
        try:
            _dispatch(scope, name, specs, family, stat)
        finally:
            logger.disabled = disabled


def run_single(request, *, resolve_context=None):
    """Local interface. Only the current host's identity-bound resolver is valid."""
    stat = _counters()
    try:
        name, batch, version, ref, catalog, specs, family = _checked_plan(request, stat)
        scope = _ACTIVE.get()
        _require(scope is not None and scope.current() and not scope.used, "authorization", "no_active_host")
        _require(scope.binding == (name, batch, version) and scope.approved, "authorization", "binding")
        _require(scope.route == _route(name, family), "authorization", "wrong_role")
        _require(ref is not None and type(resolve_context) is type(scope.resolve)
                 and resolve_context.__self__ is scope and resolve_context.__func__ is _Scope.resolve,
                 "authorization", "untrusted_resolver")
        _require(resolve_context(ref.key) is scope.evidence, "authorization", "inactive_session")
        if family == "model":
            for source in scope.evidence:
                _load(source, catalog, specs)
        _dispatch_quietly(scope, name, specs, family, stat)
        _require(stat["passed"] == stat["total"] and stat["assertions"] > 0, "partial", "incomplete")
        stat["index"] = 0
        return dict(stat, status="passed", code="ok")
    except _Stop as stop:
        result = dict(stat, status="error", code=stop.code, reason=stop.reason)
        if stop.missing:
            result["dependencies"] = list(stop.missing)
        return result
    except Blocked:
        return dict(stat, status="error", code="blocked", reason="scope_or_evidence")
    except AssertionError:
        return dict(stat, status="failed", code="assertion", reason="assertion")
    except (KeyError, ValueError, TypeError, OSError, yaml.YAMLError):
        return dict(stat, status="error", code="blocked", reason="invalid_evidence_or_source")
    except Exception:
        return dict(stat, status="error", code="runtime", reason="runtime")


def _internal(request, key):
    if (type(request) is not dict or any(type(field) is not str for field in request)
            or request.keys() != _FIELDS | {"fileSha256"}
            or type(request["fileSha256"]) is not str or not _HEX.fullmatch(request["fileSha256"])):
        return None
    internal = {field: request[field] for field in _FIELDS}
    internal["contextRef"] = _Reference(key, request["fileSha256"])
    return internal


def run_scoped(request):
    """Five-field workbench boundary. Never creates a reader, authority or transport."""
    scope = _ACTIVE.get()
    internal = _internal(request, scope.ref if scope else None)
    if internal is None:
        return dict(_counters(), status="error", code="invalid", reason="shape")
    return run_single(internal, resolve_context=scope.resolve if scope else None)


def run_authorized(request, *, runtime):
    """Trusted host entry for API-A-O-SCOPE only. No caller-supplied evidence or extra reads."""
    from types import SimpleNamespace
    from core import authorized_scope

    stat = _counters()
    internal = _internal(request, None)
    if internal is None:
        return dict(stat, status="error", code="invalid", reason="shape")
    try:
        name, batch, version, ref, _, specs, family = _checked_plan(internal, stat, scope_only=True)
        _require(_ACTIVE.get() is None, "authorization", "active_scope")
        _require(family is None and not specs[name]["contract"]["前序"] and len(specs) == 1,
                 reason="invalid_plan")
        expected = dict(scriptId=name, batchId=batch, version=version, fileSha256=ref.sha,
                        environment="测试环境", role="ops")
        # Capture once. The role check is the YAML's GET, never a preliminary duplicate.
        status, body = authorized_scope._consume(runtime, expected, specs[name]["case"]["steps"][0])
        scope = SimpleNamespace(route=("scope", "ops"), run=object(), company=None, evidence={})
        scope.evidence[name] = model.Reply(scope.run, name, None, None, status, body)
        try:
            _dispatch_quietly(scope, name, specs, None, stat)
        finally:
            scope.evidence.clear()
            body.clear()
        _require(stat["passed"] == stat["total"] == 6 and stat["assertions"] == 4, "partial", "incomplete")
        return dict(stat, status="passed", code="ok", index=0)
    except _Stop as stop:
        return dict(stat, status="error", code=stop.code, reason=stop.reason)
    except authorized_scope.Denied:
        return dict(stat, status="error", code="authorization", reason="runtime_denied")
    except authorized_scope.Unavailable:
        return dict(stat, status="error", code="blocked", reason="scope_unavailable", index=1)
    except AssertionError:
        return dict(stat, status="failed", code="assertion", reason="assertion")
    except (KeyError, ValueError, TypeError, OSError, yaml.YAMLError):
        return dict(stat, status="error", code="blocked", reason="invalid_evidence_or_source")
    except Exception:
        return dict(stat, status="error", code="runtime", reason="runtime")
