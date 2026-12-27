"""Synthetic offline three-role history cases. No runtime references or live calls."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
from email.message import Message
import io
import json
import unittest
from unittest.mock import patch

if __package__:
    from core import history_link as h
    from core import history_link_live as live
else:
    import history_link as h
    import history_link_live as live

TODAY = date(2026, 1, 3)
CO, AGENCY = str(2**53+1), "7"


def envelope(data, total=None):
    result = {"code": 200, "data": data}
    if total is not None:
        result["total"] = total
    return result


def single(**row):
    return envelope([row], 1)


def fixture():
    sample = dict(callId="demo-a", modelType="NORMAL", modelCode="X", modelName="demo-model",
                  capability="TEXT", callTime="2025-12-31 22:30:01", callStatus="SUCCESS",
                  inputTokens=50, outputTokens=3, cacheHitTokens=10, tokenUsage=53,
                  pointsConsumption=3, settlementMethod=0)
    company = dict(companyId=CO, companyName="demo-co")
    return {
        "public": envelope({}), "login": {"code": 200, "msg": "操作成功", "token": "temporary"},
        "status": envelope({"canLogin": True}),
        "current": envelope(dict(role="ENTERPRISE_ADMIN", phone="demo-e", status="NORMAL",
                                 companyId=CO, deptId=2)),
        "profile": dict(code=200, **company),
        "confirmed": single(**company),
        "calls": single(**sample), "cost": single(**sample),
        "ops_calls": single(**sample, **company, governmentId=AGENCY, modelId=5, cloudVendor="demo"),
        "primary": envelope(dict(loginPhone="demo-g", status="NORMAL", primaryAccount=True,
                                 governmentId=AGENCY, governmentName="demo-gov", permissionScope="FULL_VIEW")),
        "directory": single(**company, governmentId=AGENCY),
        "core": envelope(dict(aiTextTokenUsage=1, tokenUsage=10000, totalTokenUsage=12000)),
        "by_company": single(**company, usage=700, usageUnit="Token", pointsConsumption=4),
        "by_model": single(modelId=5, modelName="demo-model", cloudVendor="demo", capability="TEXT",
                           callCompanyCount=1, usage=123, usageUnit="Token", pointsConsumption=3),
    }


class Wire:
    def __init__(self, data, redirect=None):
        self.data, self.redirect, self.closed, self.requests = data, redirect, False, []

    def request(self, method, path, body, headers):
        assert not self.closed
        routes = {v[1]: k for k, v in {**live.base.ROUTES, **live.ROUTES}.items()}
        self.step = routes[path.split("?")[0].removeprefix(live.base.PREFIX)]
        self.requests.append(self.step)

    def getresponse(self):
        response = io.BytesIO(json.dumps(self.data[self.step]).encode())
        response.status = 302 if self.step == self.redirect else 200
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        return response

    def close(self):
        self.closed = True


class History(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.sample = self.data["calls"]["data"][0]
        self.link, self.log = {}, []

    def get(self, name, params=None):
        self.log.append((name, params))
        return self.data[name]

    def enterprise(self):
        result = {}
        h.enterprise(self.get, "demo-e", TODAY, self.link, result)
        return result

    def government(self):
        result = {}
        h.government(self.get, "demo-g", TODAY, self.link, result)
        return result

    def test_complete_chain_and_month_rollover(self):
        e = self.enterprise()
        o = {}
        h.operator(self.get, self.link, o)
        g = self.government()
        params = dict(self.log)
        self.assertEqual(params["calls"], dict(h.PAGE, capability="TEXT", callStatus="SUCCESS",
                          beginTime="2025-12-27 00:00:00", endTime="2026-01-02 23:59:59"))
        self.assertEqual(params["cost"]["endTime"], "2025-12-31 22:30:02")
        self.assertEqual(params["ops_calls"], dict(h.PAGE, callId="demo-a", companyId=2**53+1))
        self.assertEqual(params["directory"], dict(h.PAGE, keyword="demo-co"))
        self.assertEqual(params["core"], dict(range="LAST_MONTH", usageScope="APP", modelType="NORMAL"))
        self.assertEqual(params["by_company"]["startMonth"], "2025-12")
        self.assertEqual(params["by_model"]["companyName"], "demo-co")
        self.assertEqual(params["by_model"]["modelName"], "demo-model")
        self.assertEqual(e["consumption"]["points"], "equal")
        self.assertTrue(o["linked"] and g["ops_agency_match"] and g["by_model"]["ops_model_verified"])
        self.assertNotIn("demo-", json.dumps([e, o, g]))

    def test_operator_missing_directory_independent(self):
        self.enterprise()
        out = self.government()
        self.assertTrue(out["directory"]["linked"])
        self.assertNotIn("ops_agency_match", out)
        self.assertFalse(out["by_model"]["ops_model_verified"])

    def test_api_and_aligned_tz(self):
        self.sample.update(modelType="API", callTime="2026-01-01T16:00:00Z")
        self.assertEqual(h.local_time(self.sample["callTime"]).date(), date(2026, 1, 2))
        core, company, model = h.scope_queries(self.sample, "demo", TODAY)
        self.assertEqual((core["range"], core["usageScope"]), ("CURRENT_MONTH", "API"))
        self.assertEqual(company["modelType"], model["modelType"])

    def test_same_type_no_loss(self):
        self.assertFalse(h.same(False, 0))
        self.assertFalse(h.same("7", 7))
        self.assertFalse(h.same(2**53, 2**53+1))
        for bad in ("00", "+1", str(2**63), True, None, 1.0, "9.5"):
            with self.assertRaises(h.Blocked):
                h.ops_query(self.sample, bad)
        self.assertEqual(h.ops_query(self.sample, str(2**63-1))["companyId"], 2**63-1)

    def test_minimal_page_not_global_uniqueness(self):
        self.data["calls"]["total"] = 9
        self.assertEqual(self.enterprise()["sample"]["scope_total"], "many")
        for body in (envelope([], 0), envelope([{}], 2), envelope([{}, {}], 2),
                     envelope([], 1), envelope([{}], True), envelope(None, 0)):
            with self.assertRaises(h.Blocked):
                h.page(body, {})

    def test_empty_sample_never_fetch_cost(self):
        self.data["calls"] = envelope([], 0)
        with self.assertRaisesRegex(h.Blocked, "empty_page"):
            self.enterprise()
        self.assertNotIn("cost", dict(self.log))
        with self.assertRaisesRegex(h.Blocked, "no_call"):
            self.government()
        self.assertEqual(self.log[-1][0], "directory")

    def test_invalid_or_out_of_scope_call(self):
        for field, bad in (("callId", 5), ("callId", " "), ("callTime", "2026-01-03 00:00:00"),
                           ("callTime", "2025-12-26 23:59:59"), ("callTime", "2025-02-30 03:00:00"),
                           ("modelType", None), ("modelCode", ""), ("callStatus", "FAILED"),
                           ("capability", "IMAGE"), ("settlementMethod", True), ("settlementMethod", 3)):
            row = dict(self.sample, **{field: bad})
            with self.assertRaises(h.Blocked):
                h.enterprise_sample(single(**row), TODAY, {})

    def test_token_and_cache_semantics(self):
        m = h.metrics(self.sample)
        self.assertTrue(m["input_plus_output"] and m["cache_subset"])
        self.assertEqual(m["explicitCacheHitTokens"], "missing")
        m = h.metrics(dict(self.sample, cacheHitTokens=51, tokenUsage=63))
        self.assertFalse(m["input_plus_output"] or m["cache_subset"])
        m = h.metrics(dict(self.sample, inputTokens=0, outputTokens=None, tokenUsage=True))
        self.assertEqual([m[k] for k in ("inputTokens", "outputTokens", "tokenUsage")], ["zero", "null", "invalid"])
        self.assertIsNone(m["input_plus_output"])

    def test_cost_mismatches(self):
        for key in ("callId", "callTime", "modelName", "modelCode", "modelType", "capability", "companyId"):
            with self.assertRaises(h.Blocked):
                h.consumption(single(**dict(self.sample, **{key: "changed"})), self.sample, CO, {})
        out = {}
        h.consumption(single(**dict(self.sample, pointsConsumption=Decimal("3.0000000000000000001"),
                                     settlementMethod=1)), self.sample, CO, out)
        self.assertEqual(out["points"], "different")
        self.assertFalse(out["method_equal"])

    def test_exact_ops_and_no_unrelated_detail(self):
        for key, bad in (("callId", "demo"), ("companyId", int(CO)), ("companyName", "wrong"),
                         ("governmentId", None), ("callStatus", "FAILED"), ("modelName", "other")):
            data = deepcopy(self.data["ops_calls"])
            data["data"][0][key] = bad
            with self.assertRaises(h.Blocked):
                h.operations(data, self.sample, CO, "demo-co", {})
        out = {}
        self.data["ops_calls"]["data"][0].update(inputTokens=1, cacheHitTokens=None)
        h.operations(self.data["ops_calls"], self.sample, CO, "demo-co", out)
        self.assertEqual(out["compared"]["inputTokens"], "different")
        self.assertEqual(out["compared"]["cacheHitTokens"], "unavailable")

    def test_fallback_only_when_absent(self):
        self.data["profile"] = {"code": 200}
        self.assertEqual(self.enterprise()["name_source"], "confirmed")
        self.assertEqual(dict(self.log)["confirmed"], dict(h.PAGE, status="CONFIRMED", companyId=CO))
        self.log.clear()
        self.data["profile"] = dict(companyName="A", user={"companyName": "B"})
        with self.assertRaisesRegex(h.Blocked, "name_conflict"):
            self.enterprise()
        self.assertNotIn("confirmed", dict(self.log))

    def test_government_mismatch_stops_before_keyword(self):
        self.enterprise()
        self.link["agency"] = 7
        with self.assertRaisesRegex(h.Blocked, "agency_conflict"):
            self.government()
        self.assertEqual(self.log[-1][0], "primary")
        for key, bad in (("loginPhone", "other"), ("primaryAccount", 1), ("permissionScope", "DASHBOARD_ONLY")):
            with self.assertRaises(h.Blocked):
                h.primary(dict(self.data["primary"]["data"], **{key: bad}), "demo-g", {})

    def test_directory_cannot_prove_link_by_keyword_alone(self):
        self.enterprise()
        for field, value in (("companyName", "demo-co-more"), ("companyId", int(CO)), ("governmentId", "8")):
            self.data["directory"] = deepcopy(fixture()["directory"])
            self.data["directory"]["data"][0][field] = value
            with self.assertRaises(h.Blocked):
                self.government()
            self.assertEqual(self.log[-1][0], "directory")

    def test_invalid_unit_or_aggregate(self):
        for value in ("万Token", None, "unit", "积分"):
            self.assertNotIn("at_least_sample", h.usage(dict(usageUnit=value, usage=1), self.sample))
        self.enterprise()
        self.data["by_company"]["data"][0]["companyId"] = "5"
        with self.assertRaises(h.Blocked):
            self.government()
        self.assertEqual(self.log[-1][0], "by_company")

    def test_projection_strict(self):
        for data in (b'{"code":200.0}', b'{"code":true}', b'{"code":200,"data":[],"data":[]}'):
            with self.assertRaises(h.Blocked):
                live.project(data, "calls")
        data = live.project(b'{"code":200,"data":[{"pointsConsumption":0.3,"extra":"unused"}]}', "calls")
        self.assertEqual(data["data"][0], dict(pointsConsumption=Decimal("0.3")))

    def test_separate_connections_and_no_ops_input(self):
        records, clients, roles = [], [], []
        def connect(site):
            self.assertTrue(all(c.closed for c in clients))
            clients.append(Wire(self.data))
            return clients[-1]
        def read(role, sources):
            roles.append(role)
            return ("demo-e" if role == "enterprise" else "demo-g", "")
        with patch.object(live, "read_pair", read), patch.object(live, "connect", connect), \
                patch.object(live.base, "login_body", return_value={}):
            live.serial(None, None, TODAY, records.append)
        self.assertEqual(roles, ["enterprise", "government"])
        self.assertEqual([r["stage"] for r in records], ["complete", "input", "complete"])
        self.assertEqual(records[1]["requests"], [])
        self.assertTrue(all(c.closed and c.requests.count("login") == 1 for c in clients))
        self.assertNotIn("demo-", json.dumps(records))

    def test_redirect_closes_no_retry(self):
        with patch.object(live.base, "login_body", return_value={}):
            for kind in ("public", "login", "status", "current", "profile", "calls", "cost"):
                c = Wire(self.data, redirect=kind)
                with self.assertRaisesRegex(h.Blocked, "http_status"):
                    live.session(c, "enterprise", ("demo-e", ""), TODAY, {}, {"requests":[]})
                self.assertTrue(c.closed)
                self.assertEqual(c.requests[-1], kind)
                self.assertEqual(c.requests.count(kind), 1)
