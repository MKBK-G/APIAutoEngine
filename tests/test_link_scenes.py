"""Offline synthetic replies only. All verdicts enter the real checked YAML evaluator."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from decimal import Decimal
import json

import pytest

from core import cases
from core import scenes
from keywords import link_scenes as link
from core import link_scenes_live as live
from core.scope_supplement import Blocked
from keywords.link_scenes import (SAME, ORDER, ZERO, BILL, SOURCES, CURRENT, OPS, Batch, request_for)
from keywords.model_scenes import Reply

TODAY = date(2026, 11, 7)
BIG = 2**53+1


def reply(run, name, data, *, tenant=None, target=None, page=False):
    body = dict(code=200, data=data)
    if page:
        body["total"] = len(data)
    return Reply(run, name, request_for(name, tenant, target), tenant, 200, body)


def check(name, evidence):
    info = {}
    result = scenes.evaluate(cases.ROOT / "回归场景" / (name + ".yaml"), evidence, aligned=True, report=info)
    assert str(BIG) not in json.dumps(info)
    return result, info


def identity(run, tenant=BIG):
    return reply(run, CURRENT, dict(companyId=tenant, status="NORMAL", role="ENTERPRISE_ADMIN"), tenant=tenant)


def approved(strings=False):
    run = Batch(TODAY)
    tenant = str(BIG) if strings else BIG
    left, right = SOURCES[SAME]
    rows = [dict(id=100, companyId=None, auditStatus="APPROVED"),
            dict(id=101, companyId=tenant, companyName="fixture", auditStatus="APPROVED")]
    return {left: reply(run, left, rows, page=True),
            right: reply(run, right, dict(id=tenant, companyName="fixture", auditStatus="APPROVED",
                                          status="NORMAL"), target=tenant)}


def order():
    run = Batch(TODAY)
    left, right = SOURCES[ORDER]
    record = dict(companyId=BIG, rechargeRecordId="sample", submissionSequence=2, status="CONFIRMED",
                  rechargeAmount=Decimal("0.00000000000000000001"), convertedPoints=3)
    rows = [dict(record, rechargeRecordId="another", submissionSequence=None), record]
    details = [dict(record, submissionSequence=1, status="REJECTED"), dict(record)]
    return {left: reply(run, left, rows, page=True),
            right: reply(run, right, details, target="sample")}


def quota():
    run = Batch(TODAY)
    name = SOURCES[ZERO][1]
    base = dict(deptId=80, companyId=BIG, memberCount=1, assignedPointsQuotaUnlimited=False,
                assignedPointsQuota=Decimal("0.0"), consumedPoints=0, remainingPointsQuota=0)
    rows = [dict(base, deptId=61, assignedPointsQuota=None, assignedPointsQuotaUnlimited=True),
            dict(base, deptId=62, assignedPointsQuota=1), base]
    return {CURRENT: identity(run), name: reply(run, name, rows, tenant=BIG)}


def bill(name, tenant=BIG):
    run = Batch(TODAY)
    _, call, cost, remote = SOURCES[name]
    capability, status = BILL[name]
    row = dict(callTime="2026-11-06 08:00:00", callId="target", capability=capability, modelType="NORMAL",
               settlementMethod=0, pointsConsumption=Decimal("0.10"))
    calls = [dict(row, callId="unmatched", callStatus=status), dict(row, callStatus=status)]
    expenses = [dict(row, callTime="2026-11-06T00:00:00Z"), dict(row, callId="extra")]
    other = dict(row, id=98, companyId=tenant, cloudVendor="TENCENT_CLOUD", callStatus=status)
    other.pop("capability")
    return {CURRENT: identity(run, tenant), call: reply(run, call, calls, tenant=tenant, page=True),
            cost: reply(run, cost, expenses, tenant=tenant, page=True),
            remote: reply(run, remote, [other], tenant=tenant, target="target", page=True)}


def test_same_skips_missing_link_but_typed_assignment_is_required():
    result, info = check(SAME, approved())
    assert result == "fragment-pass" and info["selected"] == 2
    result, info = check(SAME, approved(True))
    assert result == "fragment-fail" and info["functional"] == "pass" and info["strict_ids"] is False


@pytest.mark.parametrize("fault", ["repeated_application", "repeated_company", "path_alias", "wrong_id",
                                   "not_approved", "wrong_status", "different_name", "late_swap",
                                   "different_run", "mixed_type", "bad_filter", "short_page", "bool"])
def test_same_cannot_guess_identity(fault):
    src = approved()
    left, right = SOURCES[SAME]
    rows, item = src[left].body["data"], src[right].body["data"]
    if fault == "repeated_application":
        rows[0]["id"] = 101
    elif fault == "repeated_company":
        rows[0]["companyId"] = BIG
    elif fault == "path_alias":
        rows[0]["companyId"] = str(BIG)
    elif fault == "wrong_id":
        item["id"] = 101
    elif fault == "not_approved":
        rows[0]["auditStatus"] = "REJECTED"
    elif fault == "wrong_status":
        item["auditStatus"] = "PENDING_REVIEW"
    elif fault == "different_name":
        item["companyName"] = "other"
    elif fault == "late_swap":
        rows[0].update(companyId=9, companyName="other")
    elif fault == "different_run":
        src[right] = replace(src[right], run=Batch(TODAY))
    elif fault == "mixed_type":
        item["id"] = str(BIG)
    elif fault == "bad_filter":
        src[left].params["pageNum"] = True
    elif fault == "short_page":
        src[left].body["total"] += 1
    elif fault == "bool":
        rows[1]["companyId"] = True
    assert check(SAME, src)[0] != "fragment-pass"


def test_order_matches_sequence_without_assuming_first_detail():
    outcome, info = check(ORDER, order())
    assert outcome == "fragment-pass" and info["same_submission"] and info["selected"] == 2
    assert info["amount_equal"] and info["points_equal"]


@pytest.mark.parametrize("fault", ["page_null", "missing_detail_round", "double", "wrong_order", "owner",
                                   "status", "other_price", "other_points", "pseudo_amount", "pseudo_round",
                                   "wrong_round", "order_repeated", "wrong_query", "strict_owner"])
def test_order_requires_round_and_numeric_equality(fault):
    src = order()
    left, right = SOURCES[ORDER]
    page, details = src[left].body["data"], src[right].body["data"]
    row = details[-1]
    if fault == "page_null":
        page[1]["submissionSequence"] = None
    elif fault == "missing_detail_round":
        row.pop("submissionSequence")
    elif fault == "double":
        details.append(dict(row))
    elif fault == "wrong_order":
        row["rechargeRecordId"] = "another"
    elif fault == "owner":
        row["companyId"] += 1
    elif fault == "status":
        row["status"] = "PENDING_CHECK"
    elif fault == "other_price":
        row["rechargeAmount"] += Decimal("0.00000000000000000001")
    elif fault == "other_points":
        row["convertedPoints"] += 1
    elif fault == "pseudo_amount":
        page[1]["convertedPoints"] = "3"
    elif fault == "pseudo_round":
        row["submissionSequence"] = True
    elif fault == "wrong_round":
        row["submissionSequence"] = 3
    elif fault == "order_repeated":
        page[0]["rechargeRecordId"] = "sample"
    elif fault == "wrong_query":
        src[right].params["rechargeRecordId"] = "another"
    elif fault == "strict_owner":
        for r in page + details:
            r["companyId"] = str(BIG)
    result, info = check(ORDER, src)
    assert result != "fragment-pass"
    if fault in ("page_null", "missing_detail_round"):
        assert result == "blocked"


def test_zero_uses_only_actual_limits_and_keeps_both_zeroes():
    result, info = check(ZERO, quota())
    assert result == "fragment-pass" and info["unlimited"] == 1 and info["zero"] == 1
    assert info["spent"] == info["remaining"] == "zero" and info["selected"] == 3


@pytest.mark.parametrize("field,value", [("assignedPointsQuotaUnlimited",x) for x in [True,None,0,"false"]] +
                         [("assignedPointsQuota",x) for x in [False,None,"0",1,Decimal("0.1")]] +
                         [("consumedPoints",None),("remainingPointsQuota",False),("companyId",1),("deptId",62)])
def test_zero_missing_false_or_numeric_zero_is_not_evidence(field,value):
    src = quota()
    src[SOURCES[ZERO][1]].body["data"][-1][field] = value
    assert check(ZERO, src)[0] != "fragment-pass"


@pytest.mark.parametrize("name", list(BILL))
def test_bills_use_original_channel_status_and_different_row_positions(name):
    outcome, info = check(name, bill(name))
    assert outcome == "fragment-pass" and info["common"] == 1
    assert info["selected"] == 2 and info["cost_row"] == 1
    assert info["same_day"] and info["points_equal"] and info["method_equal"] and info["same_owner"]
    source = bill(name, str(BIG))
    assert type(source[OPS].params["companyId"]) is int and source[OPS].params["companyId"] == BIG
    outcome, info = check(name, source)
    assert outcome == "fragment-fail" and info["functional"] == "pass" and not info["strict_ids"]


@pytest.mark.parametrize("fault", ["run", "tag", "untyped", "call_dup", "cost_dup", "ops_multiple",
    "wrong_owner", "wrong_day", "wrong_vendor", "missing_day", "wrong_status", "wrong_method",
    "invalid_points", "wrong_cost", "missing_method", "foreign_tenant", "other_channel",
    "wrong_capability", "swap_to_passing", "wrong_scope", "no_query_id", "cost_wrong_day",
    "call_type", "missing_id", "ops_call_type", "filter", "over_precision", "ops_status",
    "invalid_clock", "empty", "bool_total", "no_match", "wrong_channel_request"])
def test_fail_closed_on_mixed_bills(fault):
    name = "API-R-04T-BILL"
    src = bill(name)
    _, a, b, c = SOURCES[name]
    call, cost, remote = src[a].body["data"], src[b].body["data"], src[c].body["data"][0]
    if fault == "run":
        src[a] = replace(src[a], run=Batch(TODAY))
    elif fault == "tag":
        src[b] = replace(src[b], source=a)
    elif fault == "untyped":
        src[a] = src[a].body
    elif fault == "call_dup":
        call[0]["callId"] = "target"
    elif fault == "cost_dup":
        cost[1]["callId"] = "target"
    elif fault == "ops_multiple":
        src[c].body["total"] = 2
    elif fault == "wrong_owner":
        remote["companyId"] += 1
    elif fault == "wrong_day":
        remote["callTime"] = "2026-11-05T15:59:59Z"
    elif fault == "wrong_vendor":
        remote["cloudVendor"] = "ALIYUN"
    elif fault == "missing_day":
        cost[0].pop("callTime")
    elif fault == "wrong_status":
        call[1]["callStatus"] = "FAILED"
    elif fault == "wrong_method":
        remote["settlementMethod"] = False
    elif fault == "invalid_points":
        cost[0]["pointsConsumption"] = "0.1"
    elif fault == "wrong_cost":
        cost[0]["pointsConsumption"] = Decimal("0.11")
    elif fault == "missing_method":
        call[1].pop("settlementMethod")
    elif fault == "foreign_tenant":
        src[a] = replace(src[a], company=BIG-1)
    elif fault == "other_channel":
        remote["modelType"] = "API"
    elif fault == "wrong_capability":
        cost[0]["capability"] = "VIDEO"
    elif fault == "swap_to_passing":
        cost[1].update(callId="unmatched", settlementMethod=1)
    elif fault == "wrong_scope":
        src[c].params["companyId"] += 1
    elif fault == "no_query_id":
        src[c].params.pop("callId")
    elif fault == "cost_wrong_day":
        cost[0]["callTime"] = "2026-11-01 00:00:00"
    elif fault == "call_type":
        cost[0]["callId"] = 11
    elif fault == "missing_id":
        call[0].pop("callId")
    elif fault == "ops_call_type":
        remote["callId"] = True
    elif fault == "filter":
        src[a].params["callStatus"] = "FAILED"
    elif fault == "over_precision":
        remote["pointsConsumption"] = Decimal("0.100000000000000000000001")
    elif fault == "ops_status":
        remote["callStatus"] = "FAILED"
    elif fault == "invalid_clock":
        remote["callTime"] = "2026-11-06T08:00:00+08:90"
    elif fault == "empty":
        src[a].body.update(data=[], total=0)
    elif fault == "bool_total":
        src[c].body["total"] = True
    elif fault == "no_match":
        cost[0]["callId"] = "other"
    elif fault == "wrong_channel_request":
        src[b].params["modelType"] = "API"
    assert check(name, src)[0] != "fragment-pass"



def fixture_sessions(fault=None):
    inbox = {**approved(), **order(), **quota()}
    for name, (cap, status) in BILL.items():
        records = bill(name)
        _, a, b, c = SOURCES[name]
        for source in (a, b, c):
            item = records[source]
            for row in item.body["data"]:
                row["callId"] += cap if fault != "shared" else ""
            inbox[source if source != c else "target" + cap] = item
        if fault == "empty":
            inbox[a].body.update(total=0, data=[])
        if fault == "mismatch" and cap == "TEXT":
            inbox[b].body["data"][0]["pointsConsumption"] = 0
    if fault == "missing":
        inbox[link.PAID].body["data"][1].pop("submissionSequence")
        inbox[link.APPLY].body["data"][1].pop("companyId")
    trace = []

    @contextmanager
    def session(role):
        trace.append(role)

        def read(source, params):
            assert (source in link.OPS_SOURCES) == (role == "ops")
            trace.append(source)
            if source == OPS:
                assert set(params) == {"pageNum", "pageSize", "callId", "companyId"}
                assert params["companyId"] == BIG and params["pageNum"] == params["pageSize"] == 1
                item = inbox.pop(params["callId"])
            else:
                item = inbox.pop(source)
                assert params == item.params
            return 200, item.body

        try:
            yield read
        finally:
            trace.append("close-" + role)
    return session, trace


@pytest.mark.parametrize("fault", [None, "missing", "empty", "shared", "mismatch"])
def test_real_entry_serial_only(fault):
    session, trace = fixture_sessions(fault)
    result = live.run_batch(session, TODAY)
    assert set(result) == set(SOURCES)
    assert trace[:2] == ["enterprise", CURRENT] and trace[-1] == "close-ops"
    assert trace.index("ops") == trace.index("close-enterprise") + 1
    assert all(trace.count(n) <= 1 for n in set(trace) - {OPS})
    assert "target" not in json.dumps(result) and str(BIG) not in json.dumps(result)
    assert result[ZERO]["result"] == "fragment-pass"
    assert trace.count(OPS) == {"empty": 0, "shared": 0, "mismatch": 2}.get(fault, 3)
    if fault == "missing":
        assert link.DETAIL not in trace and link.COMPANY not in trace
        assert result[SAME]["result"] == result[ORDER]["result"] == "blocked"
    elif fault is None:
        assert all(r["result"] == "fragment-pass" for r in result.values())
    elif fault == "mismatch":
        assert result["API-R-04T-BILL"]["reason"] == "billing_conflict"
    else:
        assert all(result[k]["result"] == "blocked" for k in BILL)


def test_secure_projection_and_read_scope():
    raw = b'{"code":200,"data":[{"rechargeAmount":0.0123456789123456789,"other":"secret"}],"ignored":2}'
    assert live.project(link.PAID, raw) == {"code": 200, "data": [{"rechargeAmount": Decimal("0.0123456789123456789")}]}
    with pytest.raises(Blocked):
        live.project(OPS, b'{"code":200,"data":[{"callId":"a","callId":"b"}]}')
    with pytest.raises(Blocked):
        live.project(OPS, b'{"code":true,"data":[]}')
    with pytest.raises(Blocked):
        live.project(OPS, b'{"code":200,"data":[{"pointsConsumption":NaN}]}')
    with pytest.raises(Blocked):
        live.run_batch(lambda: None, TODAY, {"previous": True})


def test_fail_closed_before_session(monkeypatch):
    monkeypatch.setitem(live.PLAN, link.PAID, ("GET", "/ops/other", "status"))
    with pytest.raises((Blocked, AssertionError)):
        live.run_batch(lambda role: pytest.fail("opened before checking"), TODAY)


def test_cleanup_on_wrong_identity(monkeypatch):
    closed = []
    class Conn:
        def close(self):
            closed.append(True)
    monkeypatch.setattr(live.auth, "connect", lambda _: Conn())
    monkeypatch.setattr(live.auth, "call", lambda *args, **kwargs: {"canLogin": True})
    monkeypatch.setattr(live, "login_body", lambda *args: {})
    monkeypatch.setattr(live, "enterprise_input", lambda ref: ("sample", "demo"))
    monkeypatch.setattr(live, "metadata_request", lambda *args: (200, {"data": {"phone": "unrelated"}}))
    source, log = {"ref": "fixture"}, {}
    with pytest.raises(Blocked):
        with live.private_session("enterprise", source, None, log) as read:
            read(CURRENT, None)
    assert closed == [True] and not source and log["enterprise"]["released"]
    assert not log["enterprise"]["verified"] and "sample" not in json.dumps(log)
    with pytest.raises(Blocked):
        with live.private_session("enterprise", {}, None, log):
            pytest.fail("repeated enterprise login")
    with pytest.raises(Blocked):
        with live.private_session("ops", {}, None, {}):
            pytest.fail("wrong order")


@pytest.mark.parametrize("key,value", [("cloudVendor", "ALIYUN"), ("cloudVendor", None),
                                       ("companyId", "123"), ("callStatus", "FAILED")])
def test_conflicting_optional_fields_do_not_override_target(key, value):
    name = "API-R-04T-BILL"
    evidence = bill(name)
    evidence[SOURCES[name][2]].body["data"][0][key] = value
    assert check(name, evidence)[0] != "fragment-pass"


@pytest.mark.parametrize("key", ["callId", "companyId", "modelType", "cloudVendor", "callTime",
                                  "callStatus", "pointsConsumption", "settlementMethod", "id"])
def test_all_declared_operator_join_fields_required(key):
    name = "API-R-04I-BILL"
    evidence = bill(name)
    evidence[OPS].body["data"][0].pop(key)
    assert check(name, evidence)[0] != "fragment-pass"


def test_security_plan_is_pinned(monkeypatch):
    spec = cases.ROOT / "回归场景" / (SAME + ".yaml")
    assert scenes.evaluate(spec, approved(), aligned=1) == "blocked"
    real = cases.load_case

    def injected(path):
        data = real(path)
        if path == str(spec):
            data["case"]["steps"][2] = {"send_get": {"url": "/unapproved"}}
        return data
    monkeypatch.setattr(cases, "load_case", injected)
    assert check(SAME, approved())[0] == "blocked"


def test_dual_session_exact_wire_and_cleanup(monkeypatch):
    import sys
    from types import SimpleNamespace
    dry, _ = fixture_sessions()
    seen, log = [], {}
    source = {"ref": "fixture", "username": "synthetic", "password": "test-only"}
    class Conn:
        def __init__(self, role):
            self.role = role
            self.cm = dry(role)
            self.read = self.cm.__enter__()

        def close(self):
            seen.append("closed-" + self.role)
            self.cm.__exit__(None, None, None)

    def connect(site):
        if seen:
            assert seen[-1] == "closed-enterprise" and log["enterprise"]["released"]
            return Conn("ops")
        return Conn("enterprise")

    def use_runtime(role, refs, login, *, environment):
        assert role == "ops" and environment == "测试环境" and seen[-1] == "closed-enterprise"
        login(*refs.values())

    def auth(conn, record, step, *args, **kwargs):
        seen.append(step)
        return {"canLogin": True}

    def metadata(conn, record, name, params, token):
        if name == CURRENT:
            http, body = conn.read(name, params)
            body["data"]["phone"] = "synthetic"
            return http, body
        assert name == live.ROLE
        return 200, {"code": 200, "data": {"monthlyNewEntryCount": 0, "pendingSelfApplyCount": 0}}

    monkeypatch.setitem(sys.modules, "runtime_inputs", SimpleNamespace(
        ROLES={"ops": SimpleNamespace(names=("a", "b"))}, use_runtime=use_runtime))
    monkeypatch.setattr(live.auth, "connect", connect)
    monkeypatch.setattr(live.auth, "call", auth)
    monkeypatch.setattr(live, "enterprise_input", lambda x: ("synthetic", "example"))
    monkeypatch.setattr(live, "login_body", lambda *args: {})
    monkeypatch.setattr(live, "metadata_request", metadata)
    monkeypatch.setattr(live, "exchange", lambda conn, token, log, src, params: conn.read(src, params))
    results = live.run_batch(lambda r: live.private_session(r, source, None, log), TODAY)
    assert all(r["result"] == "fragment-pass" for r in results.values())
    assert seen == [s for r in ("enterprise", "ops") for s in ("public", "login", "status", "closed-" + r)]
    assert all(s["verified"] and s["released"] for s in log.values())
    assert not source and "synthetic" not in json.dumps([results, log])


def test_no_query_after_mismatched_tenant_or_double_use(monkeypatch):
    entered = []
    class Conn:
        def close(self):
            entered.append("closed")
    monkeypatch.setattr(live.auth, "connect", lambda _: Conn())
    monkeypatch.setattr(live.auth, "call", lambda *a, **kw: {"canLogin": True})
    monkeypatch.setattr(live, "enterprise_input", lambda x: ("synthetic", "example"))
    monkeypatch.setattr(live, "login_body", lambda *args: {})
    monkeypatch.setattr(live, "metadata_request", lambda *a:
                        (200, {"code": 200, "data": dict(phone="synthetic", role="ENTERPRISE_ADMIN",
                                                       companyId=BIG, status="NORMAL")}))
    monkeypatch.setattr(live, "exchange", lambda *a: entered.append(a[3]))
    with live.private_session("enterprise", {"ref": "test"}, None, {}) as read:
        with pytest.raises(Blocked):
            read(link.QUOTA, {})
        read(CURRENT, None)
        with pytest.raises(Blocked):
            read(CURRENT, None)
        with pytest.raises(Blocked):
            read(link.PAID, link.request_for(link.PAID))
        for params in ({"extra": 1}, {"pageNum": True}, {"modelType": "API"}):
            with pytest.raises(Blocked):
                read(link.QUOTA, params)
        read(link.QUOTA, {})
        with pytest.raises(Blocked):
            read(link.QUOTA, {})
    assert entered == [link.QUOTA, "closed"]


@pytest.mark.parametrize("n", [link.COMPANY, link.DETAIL, OPS, "API-04T-E", "API-04V-E-COST"])
def test_only_exact_transport_parameters(n):
    from urllib.parse import urlsplit, parse_qs
    from types import SimpleNamespace
    trace = []

    class Wire:
        def request(self, method, route, body, headers):
            trace.append((method, route, body))

        @contextmanager
        def getresponse(self):
            yield SimpleNamespace(status=200, headers=SimpleNamespace(get_content_type=lambda: "application/json"),
                                  read=lambda _: b'{"code":200,"data":[],"other":"discarded"}')

    target = {link.COMPANY: str(BIG), link.DETAIL: "test&order", OPS: "typed-id"}.get(n)
    params = request_for(n, None if n in (link.COMPANY, link.DETAIL) else BIG, target)
    record = {"requests": []}
    code, body = live.exchange(Wire(), "test-only", record, n, params)
    assert code == 200 and body == {"code": 200, "data": []}
    assert len(trace) == len(record["requests"]) == 1
    verb, url, payload = trace[0]
    parsed = urlsplit(url)
    assert parsed.path == live.PREFIX + live.PLAN[n][1].replace("{id}", str(BIG))
    if n == OPS:
        assert verb == "POST" and not parsed.query
        assert json.loads(payload) == dict(pageNum=1, pageSize=1, callId="typed-id", companyId=BIG)
    else:
        assert verb == "GET" and not payload
        assert parse_qs(parsed.query) == ({} if n == link.COMPANY else {k: [str(v)] for k,v in params.items()})
    for field in (str(BIG), "test&order", "typed-id", "test-only"):
        assert field not in json.dumps(record)


def test_no_cross_day_window_or_id_substitution():
    name = "API-R-04T-BILL"
    src = bill(name)
    for code in SOURCES[name][1:]:
        for row in src[code].body["data"]:
            row["callTime"] = "2026-10-31 23:59:59"
    assert check(name, src)[1]["reason"] == "outside_original_window"
    src = bill(name)
    src[OPS].body["data"][0]["callId"] = "other"
    assert check(name, src)[0] == "fragment-fail"


def test_no_picker_after_invalid_first_candidate():
    src = order()
    rows = src[link.PAID].body["data"]
    rows[0].update(submissionSequence=1, convertedPoints=None)
    assert check(ORDER, src)[0] == "blocked"
    src = quota()
    src[link.QUOTA].body["data"][1].update(assignedPointsQuota=0, consumedPoints=None)
    assert check(ZERO, src)[0] == "blocked"
    src = approved()
    src[link.APPLY].body["data"][0].update(companyId=1)
    assert check(SAME, src)[0] == "blocked"
