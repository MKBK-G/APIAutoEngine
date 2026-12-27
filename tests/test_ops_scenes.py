"""Use the public scene evaluator, checked files and synthetic inputs. No live credentials."""
from dataclasses import replace
from decimal import Decimal
import json

import pytest

from core import cases
from core import scenes
from keywords.model_scenes import Reply
from keywords.ops_scenes import Batch, SOURCES, VENDORS, request_for


MONTH = "2026-03"
BIG = 2**53 + 1
DATE = "2026-03-14"
RV = "API-R-RV-TX"
MODEL = "API-R-00-TX"


def capture(run, source, data, *, total=None, page=1, target=None):
    body = dict(code=200, data=data)
    if total is not None:
        body["total"] = total
    return Reply(run, source, request_for(source, run, page, target), None, 200, body)


def evaluate(name, source):
    report = {}
    result = scenes.evaluate(cases.ROOT / "回归场景" / (name + ".yaml"), source, aligned=True, report=report)
    return result, report


def rv_fixture(code="TX"):
    run = Batch(MONTH)
    log, card = SOURCES["API-R-RV-" + code]
    row = dict(billMonth=MONTH, cloudVendor=VENDORS[code], status="SUCCESS")
    money = dict(platformCost=Decimal("0.3"), vendorCost=Decimal("0.1"), costDiff=Decimal("-0.2"))
    overview = dict(cloudVendor=VENDORS[code], billMonth=MONTH, platform=1, connected=True,
                    monthRows=[dict(billMonth=MONTH, platform=1, **money)], **money)
    return {log: capture(run, log, [row, dict(row)], total=2), card: capture(run, card, overview)}


@pytest.mark.parametrize("code", ["TX", "ALI"])
def test_rv_actual_yaml_and_unbound_arithmetic(code):
    src = rv_fixture(code)
    name = "API-R-RV-" + code
    result, info = evaluate(name, src)
    assert result == "fragment-pass" and info["same_month_success"] == 2
    assert info["formula"] is True and info["diff_extracted"] is True
    card = src[SOURCES[name][1]].body["data"]
    del card["platform"]
    result, info = evaluate(name, src)
    assert result == "fragment-fail" and info["step"] == 10
    assert info["platform_type"] == "missing" and info["request_scope"] is True
    assert info["response_scope"] is False and info["formula"] is True
    assert info["diff_extracted"] is False and info["diff_type"] == "number"


@pytest.mark.parametrize("value", [True, False, None, "1", 1.0, Decimal("1"), 2, [], {}])
def test_rv_response_platform_is_exact_integer(value):
    src = rv_fixture()
    src[SOURCES[RV][1]].body["data"]["platform"] = value
    result, info = evaluate(RV, src)
    assert result == "fragment-fail" and info["step"] == 10 and not info["diff_extracted"]


@pytest.mark.parametrize("fault", ["different_run", "request_month", "request_vendor", "request_platform",
                                   "late_vendor", "empty", "month", "status", "month_shape", "total",
                                   "missing_amount", "bool_amount", "string_amount", "swapped_formula",
                                   "card_month", "card_vendor", "row_month", "row_scope", "two_rows",
                                   "neglected_precision", "rows_formula", "connected_type", "invalid_number"])
def test_rv_does_not_pass_inconsistent_evidence(fault):
    src = rv_fixture()
    log, card = SOURCES[RV]
    top = src[card].body["data"]
    row = src[log].body["data"][0]
    if fault == "different_run":
        src[card] = replace(src[card], run=Batch(MONTH))
    elif fault.startswith("request"):
        key, value = {"request_month": ("billMonth", "2025-01"), "request_vendor": ("cloudVendor", "ALIYUN"),
                      "request_platform": ("platform", True)}[fault]
        src[card].params[key] = value
    elif fault == "late_vendor":
        src[log].body["data"][1]["cloudVendor"] = "ALIYUN"
    elif fault == "empty":
        src[log].body.update(data=[], total=0)
    elif fault == "month":
        row["billMonth"] = "2026-02"
    elif fault == "status":
        row["status"] = "FAILED"
    elif fault == "month_shape":
        row["billMonth"] = "2026-3"
    elif fault == "total":
        src[log].body["total"] = True
    elif fault == "missing_amount":
        top.pop("costDiff")
    elif fault == "bool_amount":
        top["vendorCost"] = False
    elif fault == "string_amount":
        top["platformCost"] = "0.3"
    elif fault == "swapped_formula":
        top["costDiff"] = Decimal("0.2")
    elif fault == "card_month":
        top["billMonth"] = "2026-02"
    elif fault == "card_vendor":
        top["cloudVendor"] = "ALIYUN"
    elif fault == "row_month":
        top["monthRows"][0]["billMonth"] = "2026-04"
    elif fault == "row_scope":
        top["monthRows"][0]["platform"] = True
    elif fault == "two_rows":
        top["monthRows"] *= 2
    elif fault == "neglected_precision":
        top["costDiff"] = Decimal("-0.2000000000000000000000000000001")
    elif fault == "rows_formula":
        top["monthRows"][0]["costDiff"] = 0
    elif fault == "connected_type":
        top["connected"] = 1
    elif fault == "invalid_number":
        top["vendorCost"] = Decimal("Infinity")
    assert evaluate(RV, src)[0] != "fragment-pass"


def model(code, identity, date):
    return dict(cloudVendor=VENDORS[code], status="LISTED", modelType="NORMAL", id=identity,
                capability="TEXT", modelCode="sample", effectiveDate=date, billingMode="demo")


def model_fixture(code="TX", first=None, second=DATE, strings=False):
    run = Batch(MONTH)
    listing, detail = SOURCES["API-R-00-" + code]
    rows = [model(code, str(i) if strings else i, date) for i, date in
            [(BIG, first), (BIG+1, second), (BIG+2, DATE)]]
    return {listing: [capture(run, listing, rows, total=len(rows))],
            detail: [capture(run, detail, dict(row), target=row["id"]) for row in rows[:2]]}


@pytest.mark.parametrize("code", list(VENDORS))
def test_model_separates_first_and_dated_and_strict(code):
    name = "API-R-00-" + code
    src = model_fixture(code)
    result, info = evaluate(name, src)
    assert result == "fragment-pass" and info["strict_int64"] is True and info["functional"] == "pass"
    assert info["first"]["valid_equal"] is False and info["dated"]["valid_equal"] is True
    assert info["dated"]["row"] == 2 and info["first"]["metadata"] is True
    result, info = evaluate(name, model_fixture(code, strings=True))
    assert result == "fragment-fail" and info["strict_int64"] is False and info["functional"] == "pass"
    assert str(BIG) not in json.dumps(info)
    shared = model_fixture(code, first=DATE)
    shared[SOURCES[name][1]].pop()
    result, info = evaluate(name, shared)
    assert result == "fragment-pass" and info["reused"] is True and info["dated"]["row"] == 1


@pytest.mark.parametrize("value,kind", [(None,"null"), ("","empty"), ("   ","blank"),
                                       ("2026-02-29","invalid"), (1,"wrong_type"),
                                       ("2026-01-01T00:00:00+23:99","invalid"), ("missing","missing")])
def test_no_valid_dates_cannot_pass(value, kind):
    src = model_fixture()
    listing, detail = SOURCES[MODEL]
    src[detail].pop()
    for row in [*src[listing][0].body["data"], src[detail][0].body["data"]]:
        if value == "missing":
            row.pop("effectiveDate")
        else:
            row["effectiveDate"] = value
    result, info = evaluate(MODEL, src)
    assert result == "blocked" and info["first"]["valid_equal"] is False
    assert info["first"]["list_date"] == kind and info["first"]["detail_date"] == kind


@pytest.mark.parametrize("fault", ["duplicate", "alias", "float", "bool", "overflow", "negative", "sci",
    "leading_zero", "wrong_sample", "swap", "repeat", "scope", "vendor", "status", "channel", "run",
    "date_missing", "date_different", "wrong_type_id", "http", "request_path", "missing_sample",
    "unmatched_code", "unmatched_cap", "list_vendor", "short", "same_instant"])
def test_00_rejects_wrong_binding(fault):
    src = model_fixture()
    listing, detail = SOURCES[MODEL]
    page = src[listing][0]
    rows = page.body["data"]
    item = src[detail][1]
    row = item.body["data"]
    invalid = {"duplicate": BIG, "alias": str(BIG), "float": float(BIG), "bool": True,
               "overflow": 2**63, "negative": -1, "sci": "3e1", "leading_zero": "01"}
    if fault in invalid:
        rows[-1]["id"] = invalid[fault]
    elif fault == "wrong_sample":
        src[detail][1] = capture(item.run, detail, dict(rows[2]), target=BIG+2)
    elif fault == "swap":
        src[detail].reverse()
    elif fault == "repeat":
        src[detail].append(item)
    elif fault == "scope":
        page.params["status"] = "UNLISTED"
    elif fault == "vendor":
        row["cloudVendor"] = "ALIYUN"
    elif fault == "status":
        row["status"] = "UNLISTED"
    elif fault == "channel":
        row["modelType"] = "API"
    elif fault == "run":
        src[detail][1] = replace(item, run=Batch(MONTH))
    elif fault == "date_missing":
        row.pop("effectiveDate")
    elif fault == "date_different":
        row["effectiveDate"] = "2026-04-02"
    elif fault == "wrong_type_id":
        row["id"] = str(BIG+1)
    elif fault == "http":
        src[detail][1] = replace(item, status_code=302)
    elif fault == "request_path":
        item.params["id"] = str(BIG+1)
    elif fault == "missing_sample":
        src[detail].pop()
    elif fault == "unmatched_code":
        row["modelCode"] = "wrong"
    elif fault == "unmatched_cap":
        row["capability"] = "VIDEO"
    elif fault == "list_vendor":
        rows[2]["cloudVendor"] = "ALIYUN"
    elif fault == "short":
        page.body["total"] += 1
    elif fault == "same_instant":
        rows[1]["effectiveDate"] = "2026-03-14T08:00:00+08:00"
        row["effectiveDate"] = "2026-03-14T00:00:00Z"
    assert evaluate(MODEL, src)[0] != "fragment-pass"


def test_live_runner_end_to_end_synthetic(monkeypatch, capsys):
    from core import ops_scenes_live as live
    session, calls, source = synthetic_session(monkeypatch)
    results = live.run_batch(session, MONTH)
    assert list(results) == list(SOURCES)
    assert [x["result"] for x in results.values()] == [
        "fragment-fail", "fragment-pass", "fragment-fail", "fragment-pass", "blocked", "blocked"]
    assert results[MODEL]["dated"]["page"] == 4
    assert results["API-R-00-ALI"]["reused"] is True
    assert results["API-R-00-VOL"]["covered"] == 30
    assert results["API-R-00-DX"]["first"]["metadata"] is True
    assert results[RV]["formula"] is True and results[RV]["step"] == 10
    assert calls.count("/login") == 1 and calls[-1] == "close"
    assert calls.count("/ops/model/page") == 9
    assert len([s for s in calls if s.startswith("/ops/model/") and s != "/ops/model/page"]) == 5
    assert calls.count("/ops/vendor-reconciliation/sync-records") == 2
    assert calls.count("/ops/vendor-reconciliation/overview") == 2
    assert len(calls) == 23
    assert not source and capsys.readouterr() == ("", "")
    assert all(x not in json.dumps(results) for x in ("synthetic", str(BIG), "demo", "discard"))


def synthetic_session(monkeypatch, fault=None):
    from io import BytesIO
    from types import SimpleNamespace
    import sys
    from core import ops_scenes_live as live
    calls = []
    samples = {}
    private = dict(username="demo", password="discard")
    sessions = {}
    scope = {v: k for k, v in VENDORS.items()}

    class Transport:
        def request(self, method, path, body, headers):
            prefix = "/model-hub-api/admin-api"
            assert path.startswith(prefix)
            path = path[len(prefix):]
            calls.append(path)
            if fault == "transport" and len(calls) == 1:
                raise OSError("synthetic")
            message = dict(code=200)
            payload = json.loads(body) if body else {}
            if path == "/login/public-key":
                message["data"] = {}
            elif path == "/login":
                message.update(msg="操作成功", token="synthetic")
            else:
                assert headers.get("Authorization") == "Bearer synthetic"
                if path == "/account/status":
                    message["data"] = {"canLogin": True}
                elif path == "/ops/company/statistics":
                    message["data"] = {} if fault == "role" else dict(monthlyNewEntryCount=1, pendingSelfApplyCount=0)
                elif path.startswith("/ops/vendor-reconciliation/"):
                    assert method == "POST" and path.rsplit("/",1)[1] in ("sync-records", "overview")
                    code = scope[payload["cloudVendor"]]
                    name = SOURCES["API-R-RV-" + code][int(path.endswith("overview"))]
                    item = rv_fixture(code)[name]
                    assert payload == item.params
                    message = item.body
                    if code == "TX" and path.endswith("overview"):
                        del message["data"]["platform"]
                    if fault == "log" and code == "TX" and path.endswith("sync-records"):
                        message["data"][0]["status"] = "FAILED"
                elif path == "/ops/model/page":
                    code = scope[payload["cloudVendor"]]
                    page = payload["pageNum"]
                    assert method == "POST" and payload == request_for("API-00-O-"+code, Batch(MONTH), page)
                    total = {"TX": 56, "ALI": 12, "VOL": 31, "DX": 1}[code]
                    rows = []
                    start = (page-1)*10
                    for i in range(start, min(start+10, total)):
                        idx = BIG + 100*list(VENDORS).index(code) + i
                        identity = str(idx) if code == "TX" else idx
                        dated = (code == "TX" and i == 32) or (code == "ALI" and i == 0)
                        row = model(code, identity, DATE if dated else None)
                        rows.append(row)
                        samples[str(identity)] = row
                    if fault == "drift" and code == "TX" and page == 2:
                        total += 1
                    message.update(data=rows, total=total)
                elif path.startswith("/ops/model/"):
                    assert method == "GET" and body is None
                    message["data"] = dict(samples[path.rsplit("/",1)[1]])
                else:
                    pytest.fail("unexpected route")
            self.message = message

        def getresponse(self):
            raw = json.dumps(self.message, default=float).encode()
            answer = BytesIO(raw)
            answer.status = 302 if fault == "redirect" else 200
            answer.headers = SimpleNamespace(get_content_type=lambda: "application/json")
            return answer

        def close(self):
            calls.append("close")

    runtime = SimpleNamespace(ROLES={"ops": SimpleNamespace(names=("u","p"))})
    runtime.use_runtime = lambda role, refs, consumer, **kw: consumer(refs.pop("u"), refs.pop("p"))
    monkeypatch.setitem(sys.modules, "runtime_inputs", runtime)
    monkeypatch.setattr(live.auth, "connect", lambda _: Transport())
    monkeypatch.setattr(live, "login_body", lambda *_: {})
    return lambda: live.private_session(private, None, sessions), calls, private


@pytest.mark.parametrize("fault,expected", [("transport",1), ("role",4), ("redirect",1), ("drift",10)])
def test_error_closes_session_without_retry(monkeypatch, fault, expected):
    from core import ops_scenes_live as live
    session, calls, private = synthetic_session(monkeypatch, fault)
    with pytest.raises(Exception):
        live.run_batch(session, MONTH)
    assert len(calls) == expected+1 and calls[-1] == "close" and not private
    assert calls.count("/login") <= 1


def test_unsafe_scope_and_duplicate_projection(monkeypatch):
    from pathlib import Path
    from core import ops_scenes_live as live
    from core.scope_supplement import Blocked
    log, card = SOURCES[RV]
    raw = '{"code":200,"data":{"costDiff":0,"other":"discard","monthRows":[]}}'
    assert live.project(card, raw)["data"] == dict(costDiff=0, monthRows=[])
    with pytest.raises(Blocked):
        live.project(card, '{"code":200,"data":{"platform":1,"platform":1}}')
    with pytest.raises(Blocked):
        request_for(log, Batch(MONTH), 2)
    with pytest.raises(Blocked):
        request_for("sync", Batch(MONTH))
    with pytest.raises(Blocked):
        request_for(SOURCES[MODEL][1], Batch(MONTH), target="../download")
    tamper = cases.ROOT / "回归场景" / (RV+".yaml")
    old = Path.read_bytes
    monkeypatch.setattr(Path,"read_bytes",lambda p: old(p)+(b" " if p == tamper else b""))
    opened = []
    with pytest.raises(AssertionError):
        live.run_batch(lambda: opened.append(True), MONTH)
    assert not opened and evaluate(RV, rv_fixture())[0] == "blocked"


def test_first_log_failure_does_not_reselect_success(monkeypatch):
    from core import ops_scenes_live as live
    session, calls, _ = synthetic_session(monkeypatch, "log")
    result = live.run_batch(session, MONTH)
    assert calls.count("/ops/vendor-reconciliation/overview") == 1
    assert result[RV]["first_success"] is False and result[RV]["same_month_success"] == 1
    assert result[RV]["result"] != "fragment-pass"


def test_numeric_zero_is_extracted_independently_from_month_row_scope():
    src = rv_fixture()
    card = src[SOURCES[RV][1]].body["data"]
    for item in (card, card["monthRows"][0]):
        item.update(vendorCost=0, platformCost=0, costDiff=0)
    outcome, report = evaluate(RV, src)
    assert outcome == "fragment-pass" and report["diff_extracted"] and report["formula"] is True
    card["monthRows"][0].pop("platform")
    outcome, report = evaluate(RV, src)
    assert outcome == "fragment-fail" and report["response_scope"] and not report["row_scope"]
    assert report["row_platform_type"] == "missing" and report["row_month_equal"] is True


def test_mismatched_same_month_card_and_row_is_not_balanced():
    src = rv_fixture()
    row = src[SOURCES[RV][1]].body["data"]["monthRows"][0]
    row.update(vendorCost=1, platformCost=1, costDiff=0)
    result, report = evaluate(RV, src)
    assert report["formula"] and report["row_formula"]
    assert result == "fragment-fail" and report["row_amounts_equal"] is False


@pytest.mark.parametrize("n", [1, 2**63-1, BIG, BIG+1])
def test_same_id_and_offset_date(n):
    listing, detail = SOURCES[MODEL]
    source = model_fixture(first="2026-02-18T01:03:02.300+08:00")
    source[listing][0].body.update(total=1, data=[source[listing][0].body["data"][0]])
    source[listing][0].body["data"][0]["id"] = n
    source[detail].pop()
    source[detail][0].params["id"] = n
    source[detail][0].body["data"]["id"] = n
    result, info = evaluate(MODEL, source)
    assert result == "fragment-pass" and info["dated"]["list_date"] == "offset"
    assert info["first"]["list_strict"] is True and info["first"]["detail_strict"] is True
    assert info["first"]["date_type_equal"] and info["first"]["valid_equal"]


def test_no_first_sample_is_never_a_strict_pass():
    src = model_fixture()
    listing, detail = SOURCES[MODEL]
    src[listing][0].body.update(total=0, data=[])
    src[detail].clear()
    result, report = evaluate(MODEL, src)
    assert result == "blocked" and report["strict_int64"] is None


@pytest.mark.parametrize("bad_page", ["alias", "short", "repeat", "missing", "different_run", "drift"])
def test_bad_second_page_cannot_supply_date(bad_page):
    name, detail = SOURCES[MODEL]
    run = Batch(MONTH)
    rows = [model("TX", i, DATE if i == BIG+10 else None) for i in range(BIG, BIG+11)]
    one = capture(run, name, rows[:10], total=11)
    two = capture(run, name, rows[10:], total=11, page=2)
    src = {name: [one,two], detail: [capture(run, detail, dict(r), target=r["id"]) for r in (rows[0],rows[-1])]}
    assert evaluate(MODEL, src)[0] == "fragment-pass"
    if bad_page == "alias":
        rows[-1]["id"] = str(BIG)
    elif bad_page == "short":
        two.body["data"].clear()
    elif bad_page == "repeat":
        two.params["pageNum"] = 1
    elif bad_page == "missing":
        src[name].pop()
    elif bad_page == "different_run":
        src[name][1] = replace(two, run=Batch(MONTH))
    elif bad_page == "drift":
        two.body["total"] = 12
    assert evaluate(MODEL, src)[0] != "fragment-pass"
