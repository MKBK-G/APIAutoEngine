"""Offline only. All joins exercise the real checked YAML via scenes.evaluate."""
import pytest

from core.cases import ROOT
from core.scenes import evaluate
from keywords.model_scenes import Reply, request_for


CROSS = "API-R-00-CROSS"
VISIBLE = "API-R-KEY-TX-VISIBLE"
OP = "API-00-O-TX"
COMPANY = "API-03M-E-TX"
PLAZA = "API-00-E"
PERSONAL = "API-KEY-E-MODEL"
CURRENT = "API-A-E"
TX = "TENCENT_CLOUD"
BIG = 9007199254740993


def model(i, channel="NORMAL"):
    return dict(id=i, modelName="synthetic", modelCode="demo", capability="TEXT",
                modelType=channel, status="LISTED", effectiveDate="2026-02-03")


def enterprise(i, enabled=True):
    return dict(modelId=i, modelName="synthetic", modelCode="demo", capability="TEXT",
                enterpriseEnabled=enabled, enabledDepts=[{"deptId": 8}])


def reply(run, name, rows, *, total=None, page=1, company=9):
    payload = dict(code=200, data=rows)
    if total is not None:
        payload["total"] = total
    return Reply(run, name, request_for(name, page), None if name == OP else company, 200, payload)


def fixture():
    run = object()
    normal = [model(BIG), model(BIG + 1)]
    ops = [dict(x, cloudVendor=TX) for x in [model(1, "API"), *normal]]
    catalog = [dict(x, authorized=True, controlScope="DEPT") for x in
               [model(111), *reversed(normal)]]
    return {
        OP: [reply(run, OP, ops, total=3)],
        COMPANY: reply(run, COMPANY, [enterprise(BIG + 1), enterprise(BIG)]),
        PLAZA: reply(run, PLAZA, [dict(capability="TEXT", modelCount=3, models=catalog)]),
    }


def evaluate_case(name, evidence, report=None):
    return evaluate(ROOT / "回归场景" / (name + ".yaml"), evidence, aligned=True, report=report)


def test_cross_uses_every_normal_row_ignores_unassigned_and_rejects_late_false():
    src = fixture()
    report = {}
    assert evaluate_case(CROSS, src, report) == "fragment-pass"
    assert report["matched"] == 2
    assert report["unassigned"] == 1
    assert report["strict_int64"] is True
    src[PLAZA].json()["data"][0]["models"][-1]["authorized"] = False
    assert evaluate_case(CROSS, src) == "fragment-fail"

def department(run, vendor, selected=True):
    def dept(identifier, checked):
        children = [dict(enterprise(i), deptEnabled=checked) for i in (BIG, BIG+1)]
        return dict(deptId=identifier, children=children, companyEnabledModelCount=2,
                    enabledModelCount=2 if checked else 0)

    name = "API-03M-E-" + vendor + "-DEPT"
    return reply(run, name, [dept(7, False), dept(8, selected)])


def department_case(vendor="TX", selected=True):
    original = fixture()
    run = original[COMPANY].run
    name = "API-03M-E-" + vendor
    company = [enterprise(i) for i in (BIG+1, BIG)]
    if not selected:
        for item in company:
            item["enabledDepts"] = []
    return {
        CURRENT: reply(run, CURRENT, dict(companyId=9, deptId=8,
                                          role="ENTERPRISE_ADMIN", status="NORMAL")),
        PLAZA: original[PLAZA],
        name: reply(run, name, company),
        name + "-DEPT": department(run, vendor, selected),
    }


@pytest.mark.parametrize("vendor", ["TX", "ALI", "VOL", "DX"])
def test_checked_needs_independent_department_evidence(vendor):
    name = "API-R-03M-" + vendor
    source = department_case(vendor)
    assert evaluate_case(name, source) == "fragment-pass"
    # Both sides agree on unchecked. The positive expectation must still fail.
    assert evaluate_case(name, department_case(vendor, False)) == "fragment-fail"
    source[PLAZA].json()["data"][0]["models"][1]["authorized"] = False
    assert evaluate_case(name, source) == "blocked"
    source.pop(CURRENT)
    assert evaluate_case(name, source) == "blocked"


def visible_case():
    source = fixture()
    source.pop(OP)
    own = [dict(model(i), authorized=False) for i in (111, BIG, BIG+1)]
    source[PERSONAL] = reply(source[COMPANY].run, PERSONAL, own)
    return source


def test_visible_last_extraction_preserves_each_false_without_requiring_authorization():
    source = visible_case()
    report = {}
    assert evaluate_case(VISIBLE, source, report) == "fragment-pass"
    assert report["authorized"] == [False, False]
    assert all(v is False for v in report["authorized"])
    source[PERSONAL].json()["data"][2]["authorized"] = True
    assert evaluate_case(VISIBLE, source, report) == "fragment-pass"
    assert report["authorized"] == [True, False]
    source[PERSONAL].json()["data"][1]["authorized"] = 0
    assert evaluate_case(VISIBLE, source) != "fragment-pass"

@pytest.mark.parametrize("fault", [
    "mixed_run", "source", "vendor", "company", "untagged", "wrong_channel", "empty",
    "status", "status_code", "code", "missing_model", "alias", "float", "bool",
    "duplicate", "mismatch", "bad_company", "authorization", "page_drift", "page_repeat",
    "date_conflict", "typed_filter", "missing_count",
])
def test_no_pass_on_bad_inputs(fault):
    from dataclasses import replace
    src = fixture()
    p = src[PLAZA]
    row = p.json()["data"][0]["models"][-1]
    page = src[OP][0]
    company = src[COMPANY].json()["data"][-1]
    if fault == "mixed_run":
        src[PLAZA] = replace(p, run=object())
    elif fault == "source":
        src[PLAZA] = replace(p, source=PERSONAL)
    elif fault == "vendor":
        row["cloudVendor"] = "ALIYUN"
    elif fault == "company":
        src[PLAZA] = replace(p, company="9")
    elif fault == "untagged":
        src[PLAZA] = p.json()
    elif fault == "wrong_channel":
        row["modelType"] = "API"
    elif fault == "empty":
        src[COMPANY].json()["data"].clear()
    elif fault == "status":
        row["status"] = "UNLISTED"
    elif fault == "status_code":
        src[PLAZA] = replace(p, status_code=302)
    elif fault == "code":
        p.json()["code"] = 200.0
    elif fault == "missing_model":
        src[COMPANY].json()["data"].pop()
    elif fault == "alias":
        row["id"] = str(BIG)
    elif fault == "float":
        row["id"] = float(BIG)
    elif fault == "bool":
        row["id"] = True
    elif fault == "duplicate":
        row["id"] = BIG+1
    elif fault == "mismatch":
        company["modelCode"] = "wrong"
    elif fault == "bad_company":
        company["enterpriseEnabled"] = 1
    elif fault == "authorization":
        row["authorized"] = 1
    elif fault == "page_drift":
        page.json()["total"] += 1
    elif fault == "page_repeat":
        src[OP].append(page)
    elif fault == "date_conflict":
        row["effectiveDate"] = "2026-02-04"
    elif fault == "typed_filter":
        src[OP][0] = replace(page, params=dict(page.params, pageNum=True))
    elif fault == "missing_count":
        p.json()["data"][0].pop("modelCount")
    assert evaluate_case(CROSS, src) != "fragment-pass"


def test_string_id_separate_contract_and_date_diagnostics():
    src = fixture()
    for rows, field in [(src[OP][0].body["data"], "id"), (src[COMPANY].body["data"], "modelId"),
                        (src[PLAZA].body["data"][0]["models"], "id")]:
        for item in rows:
            item[field] = str(item[field])
    src[OP][0].body["data"][1]["effectiveDate"] = None
    report = {}
    assert evaluate_case(CROSS, src, report) == "fragment-pass"
    assert report["strict_int64"] is False and report["version"] == "not_declared"
    assert report["dates"] == {"null/date": 1, "raw_equal": 1}


def test_live_sequence_reuses_sources_and_closes_before_switch():
    from contextlib import contextmanager
    from core.model_scenes_live import run_batch
    from keywords.model_scenes import VENDOR
    trace = []
    original = department_case()
    models = [dict(model(i), cloudVendor=TX) for i in (BIG, BIG+1)]
    ops = [dict(model(i, "API"), cloudVendor=TX) for i in range(1, 60)] + models
    personal = visible_case()[PERSONAL].body
    offset = {v: 10*i for i, v in enumerate(dict.fromkeys(VENDOR.values()))}
    group = original[PLAZA].body["data"][0]
    group["models"].extend(dict(model(i+n), authorized=True, controlScope="DEPT")
                           for n in offset.values() if n for i in (BIG, BIG+1))
    group["modelCount"] = len(group["models"])

    def read(source, params):
        trace.append(source)
        if source == OP:
            start = (params["pageNum"]-1)*10
            return 200, dict(code=200, total=61, data=ops[start:start+10])
        if source == PERSONAL:
            return 200, personal
        if source in VENDOR:
            from copy import deepcopy
            dept = source.endswith("-DEPT")
            body = deepcopy(original[COMPANY + ("-DEPT" if dept else "")].body)
            for row in body["data"]:
                for item in row["children"] if dept else [row]:
                    item["modelId"] += offset[VENDOR[source]]
            return 200, body
        return 200, original[source].body

    @contextmanager
    def session(role):
        trace.append("open-" + role)
        try:
            yield read
        finally:
            trace.append("close-" + role)

    report = run_batch(session)
    assert list(report) == [CROSS, *("API-R-03M-" + x for x in ("TX","ALI","VOL","DX")), VISIBLE]
    assert [r["result"] for r in report.values()] == ["fragment-pass"] * 6
    assert report[VISIBLE]["authorized_counts"] == {"true": 0, "false": 2}
    assert trace[:10] == ["open-ops"] + [OP]*7 + ["close-ops", "open-enterprise"]
    assert trace[-1] == "close-enterprise"
    for endpoint in [CURRENT, PLAZA, PERSONAL, *VENDOR]:
        assert trace.count(endpoint) == 1


@pytest.mark.parametrize("fault", ["drift", "short", "wrong_filter", "duplicate", "type_alias", "total_bool"])
def test_stop_on_bad_page_before_opening_another_session(fault):
    from contextlib import contextmanager
    from core.model_scenes_live import run_batch
    from core.scope_supplement import Blocked
    trace = []

    @contextmanager
    def session(role):
        trace.append(role)

        def read(source, params):
            page = params["pageNum"]
            trace.append(page)
            start = (page - 1) * 10
            rows = [dict(model(i), cloudVendor=TX) for i in range(start+1, start+11)]
            n = 40
            if page == 2:
                if fault == "drift":
                    n = 42
                elif fault == "short":
                    rows.pop()
                elif fault == "wrong_filter":
                    rows[-1]["status"] = "UNLISTED"
                elif fault == "duplicate":
                    rows[-1]["id"] = 2
                elif fault == "type_alias":
                    rows[-1]["id"] = "2"
                elif fault == "total_bool":
                    n = True
            return 200, dict(data=rows, code=200, total=n)
        try:
            yield read
        finally:
            trace.append("closed")

    with pytest.raises((AssertionError, Blocked)):
        run_batch(session)
    assert trace == ["ops", 1, 2, "closed"]


def test_manifest_static_and_evaluator_reject_unreviewed_plans(monkeypatch):
    from pathlib import Path
    from core import cases
    from core.model_scenes_live import preflight, scene_path
    path = scene_path(CROSS)
    read = Path.read_bytes
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", lambda p: read(p) + (b"\n" if p == path else b""))
        with pytest.raises(AssertionError):
            preflight()
        assert evaluate_case(CROSS, fixture()) == "blocked"
    assert evaluate(path, fixture(), aligned=1) == "blocked"
    original = cases.load_case

    def inject(filename):
        doc = original(filename)
        if Path(filename) == path:
            doc["case"]["steps"][-1] = {"send_get": {"url": "/other"}}
        return doc

    monkeypatch.setattr(cases, "load_case", inject)
    with pytest.raises(AssertionError):
        cases.load_checked(path)


@pytest.mark.parametrize("fault", ["parent_vendor", "dept_name", "dept_id", "missing_positive",
                                   "enabled_lie", "bad_count", "own_dupe", "own_scope", "own_type",
                                   "own_model", "own_flag", "own_channel", "own_status"])
def test_model_boundaries(fault):
    if fault.startswith("own"):
        name = VISIBLE
        src = visible_case()
        rows = src[PERSONAL].body["data"]
        row = rows[-1]
        if fault == "own_dupe":
            rows.append(dict(row))
        elif fault == "own_scope":
            row["cloudVendor"] = "ALIYUN"
        elif fault == "own_type":
            row["id"] = str(row["id"])
        elif fault == "own_model":
            row.pop("modelCode")
        elif fault == "own_flag":
            row.pop("authorized")
        elif fault == "own_channel":
            row["modelType"] = "API"
        elif fault == "own_status":
            row["status"] = "UNLISTED"
    else:
        name = "API-R-03M-TX"
        src = department_case()
        dept = src[COMPANY+"-DEPT"].body["data"][1]
        if fault == "parent_vendor":
            dept["cloudVendor"] = "ALIYUN"
        elif fault == "dept_name":
            dept["children"][1]["modelName"] = "other"
        elif fault == "dept_id":
            dept["deptId"] = "8"
        elif fault == "missing_positive":
            src[PLAZA].body["data"][0]["models"][1].pop("controlScope")
        elif fault == "enabled_lie":
            dept["children"][0]["deptEnabled"] = False
        elif fault == "bad_count":
            dept["enabledModelCount"] = True
    assert evaluate_case(name, src) != "fragment-pass"


def test_secure_projection():
    import json
    from core.model_scenes_live import project, review_schema
    from core.scope_supplement import Blocked
    raw = json.dumps(dict(code=200, data=[dict(id=1, unrelated="discard")]))
    assert project(PERSONAL, raw) == {"code": 200, "data": [{"id": 1}]}
    with pytest.raises(Blocked):
        project(PERSONAL, '{"code":200,"data":[{"id":1,"id":1}]}')
    with pytest.raises(Blocked):
        review_schema({}, {"properties": {"more": {"items": {"properties": {"apiKey": {}}}}}}, set())


def test_session_cleanup_blocks_wrong_role_before_model_reads(monkeypatch):
    from core import model_scenes_live as runner
    from types import SimpleNamespace
    import sys
    trace = []
    source = {"username": "example", "password": "demo", "ref": "unused"}
    report = {}
    auth = SimpleNamespace(ROLES={"ops": SimpleNamespace(names=("u", "p"))})
    auth.use_runtime = lambda role, refs, consume, **kw: consume(refs["u"], refs["p"])
    monkeypatch.setitem(sys.modules, "runtime_inputs", auth)
    monkeypatch.setattr(runner.auth, "connect", lambda _: SimpleNamespace(close=lambda: trace.append("closed")))
    monkeypatch.setattr(runner, "login_body", lambda *_: {})
    monkeypatch.setattr(runner.auth, "call",
                        lambda c, r, kind, *a, **kw: trace.append(kind) or {"canLogin": True})
    monkeypatch.setattr(runner, "metadata_request",
                        lambda *a: trace.append(a[2]) or (200, dict(code=200, data={})))
    with pytest.raises(Exception):
        with runner.private_session("ops", source, None, report):
            pytest.fail("wrong role admitted")
    assert trace == ["public", "login", "status", runner.ROLE, "closed"]
    assert report["ops"]["released"] and list(source) == ["ref"]


def test_duplicate_vendor_claim_cannot_be_attributed_via_catalog():
    source = fixture()
    source["API-03M-E-ALI"] = reply(source[COMPANY].run, "API-03M-E-ALI", [enterprise(BIG)])
    assert evaluate_case(CROSS, source) == "fragment-fail"


@pytest.mark.parametrize("left,right,outcome", [
    ("2026-02-03", "2026-02-03T00:00:00Z", "precision_or_timezone_unknown"),
    (None, None, "null/null"),
    ("2026-02-03", "2026-02-30", "date/invalid"),
    ("2026-02-03T08:00:00+08:00", "2026-02-03T00:00:00Z", "equivalent"),
    ("2026-02-03T08:00:00+08:00", "2026-02-03T08:00:00Z", "instant_conflict"),
])
def test_date_quality_does_not_establish_version(left, right, outcome):
    source = fixture()
    source[OP][0].body["data"][1]["effectiveDate"] = left
    source[PLAZA].body["data"][0]["models"][-1]["effectiveDate"] = right
    report = {}
    result = evaluate_case(CROSS, source, report)
    assert report["dates"][outcome] == 1 and report["version"] == "not_declared"
    assert report["plaza_date_time_deviations"] >= 1
    assert result == ("fragment-fail" if outcome == "instant_conflict" else "fragment-pass")


def test_full_private_entry_synthetic(monkeypatch, capsys):
    """Drive authentication boundaries, URL serialization, projected JSON, YAML and cleanup together."""
    from io import BytesIO
    import json
    from types import SimpleNamespace
    import sys
    from core import model_scenes_live as runner
    from keywords.model_scenes import VENDOR

    trace = []
    roles = iter(["ops", "enterprise"])
    prefix = "/model-hub-api/admin-api"
    samples = {v: j*100 for j, v in enumerate(dict.fromkeys(VENDOR.values()))}
    groups = [dict(model(BIG+i), authorized=True, controlScope="DEPT") for i in samples.values()]

    class Transport:
        def __init__(self, role):
            self.role = role

        def request(self, method, path, body, headers):
            assert path.startswith(prefix)
            route = path[len(prefix):]
            trace.append((self.role, method, route))
            if route == "/login/public-key":
                self.data = {}
            elif route == "/login":
                self.data = {}
            else:
                assert headers.get("Authorization") == "Bearer synthetic"
                if route == "/account/status":
                    self.data = {"canLogin": True}
                elif route == "/ops/company/statistics":
                    self.data = dict(monthlyNewEntryCount=1, pendingSelfApplyCount=0)
                elif route == "/ops/model/page":
                    assert json.loads(body) == request_for(OP)
                    self.data = [dict(model(BIG), cloudVendor=TX)]
                elif route == "/enterprise/employee/current":
                    self.data = dict(phone="sample", status="NORMAL", companyId=9,
                                     deptId=8, role="ENTERPRISE_ADMIN")
                elif route == "/model-plaza/catalog?modelType=NORMAL":
                    self.data = [dict(capability="TEXT", modelCount=4, models=groups)]
                elif route == "/enterprise/my-api/model/list":
                    self.data = [dict(x, authorized=False) for x in groups]
                elif route in ("/enterprise/model-scope/company/list", "/enterprise/model-scope/dept/list"):
                    vendor = json.loads(body)["cloudVendor"]
                    row = enterprise(BIG+samples[vendor])
                    self.data = ([row] if "company" in route else [dict(deptId=8,
                                 children=[dict(row, deptEnabled=True)], enabledModelCount=1,
                                 companyEnabledModelCount=1)])
                else:
                    pytest.fail("unapproved request")
            self.message = dict(code=200, data=self.data)
            if route == "/login":
                self.message.update(token="synthetic", msg="操作成功")
            if route == "/ops/model/page":
                self.message["total"] = 1

        def getresponse(self):
            res = BytesIO(json.dumps(self.message).encode())
            res.status = 200
            res.headers = SimpleNamespace(get_content_type=lambda: "application/json")
            return res

        def close(self):
            trace.append((self.role, "closed", ""))

    monkeypatch.setattr(runner.auth, "connect", lambda _: Transport(next(roles)))
    monkeypatch.setattr(runner, "login_body", lambda *_: {})
    monkeypatch.setattr(runner, "enterprise_input", lambda _: ("sample", "unused"))
    auth = SimpleNamespace(ROLES={"ops": SimpleNamespace(names=("u", "p"))})
    auth.use_runtime = lambda role, refs, consume, **kw: consume(refs.pop("u"), refs.pop("p"))
    monkeypatch.setitem(sys.modules, "runtime_inputs", auth)
    source = dict(username="demo", password="unused", ref="unused")
    sessions = {}
    result = runner.run_batch(lambda role: runner.private_session(role, source, None, sessions))
    assert not source and len(result) == 6
    assert all(r["result"] == "fragment-pass" for r in result.values())
    assert [len(x["requests"]) for x in sessions.values()] == [5, 14]
    assert sessions["ops"]["released"] <= sessions["enterprise"]["requests"][0]["time"]
    assert trace[5][1] == "closed" and trace[-1][1] == "closed"
    assert len([x for x in trace if x[-1] == "/login"]) == 2
    output = json.dumps([result, sessions])
    assert not any(k in output for k in (str(BIG), "synthetic", "sample", "unused", "demo"))
    assert capsys.readouterr() == ("", "")
