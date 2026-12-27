"""Synthetic checks only. No account source, configuration or network required."""
from copy import deepcopy
from email.message import Message
import io
import json
import unittest
from unittest.mock import patch

if __package__:
    from core import scope_supplement as s
    from core import scope_supplement_live as live
else:
    import scope_supplement as s
    import scope_supplement_live as live


def fixture(strings=False):
    def key(value):
        return str(value) if strings else value

    def company_model(value, dept, enabled):
        return dict(modelId=key(value), modelName="Model" + str(value), modelCode="A" + str(value),
                    capability="IMAGE", enterpriseEnabled=enabled, enabledDepts=[{"deptId": key(dept)}])

    one, two = 2**53, 2**53 + 1
    company = [company_model(one, 7, True), company_model(two, 8, True)]
    departments = []
    for dept in (7, 8):
        children = []
        for row in reversed(company):
            child = {k: v for k, v in row.items() if k != "enabledDepts"}
            child["deptEnabled"] = row["enabledDepts"][0]["deptId"] == key(dept)
            children.append(child)
        departments.append(dict(deptId=key(dept), enabledModelCount=1, companyEnabledModelCount=2,
                                children=children))
    personal = [dict(id=r["modelId"], modelName=r["modelName"], modelCode=r["modelCode"],
                     authorized=i == 0, status="LISTED") for i, r in enumerate(reversed(company))]
    personal.append(dict(id=key(3), modelName="Other", modelCode="B", authorized=False, status="UNLISTED"))
    return company, departments, personal


class Relations(unittest.TestCase):
    def setUp(self):
        self.c, self.d, self.p = fixture()

    def check_bad(self, fn, *args):
        with self.assertRaises(s.Blocked):
            fn(*args)

    def test_shuffled_both_controls_and_preserved_order(self):
        before = deepcopy((self.c, self.d, self.p))
        r = s.scope(self.c, self.d)
        self.assertEqual((r["checked"], r["unchecked"], r["controls"]), (2, 2, "both"))
        self.assertFalse(r["first_same"])
        self.assertFalse(r["first_checked"])
        self.assertTrue(r["strict_int64"])
        self.assertFalse(s.visible(self.c, self.p)["first_same"])
        self.assertEqual(before, (self.c, self.d, self.p))
        self.assertEqual(s.scope(self.c[::-1], self.d[::-1])["checked"], 2)

    def test_string_exact_and_contract_failure(self):
        c, d, p = fixture(True)
        for result in (s.scope(c, d), s.visible(c, p)):
            self.assertFalse(result["strict_int64"])
            self.assertEqual(result["id_types"]["model"]["string"], 2)
        self.assertEqual(s.visible(c, p)["matches"], 2)
        self.assertEqual(s.scope(c, d)["checked"], 2)

    def test_int64_limits_and_precision(self):
        for v in (1, 2**53 + 1, s.MAX_ID, str(s.MAX_ID)):
            self.assertEqual(s.index([{"id": v}], "id")[0].popitem()[0], (type(v), v))
        for bad in (None, False, True, 0, -1, 1.0, float(2**53+1), "", "0", "01", " 1",
                    "１２", "+2", "1.0", "1e3", "1\n", 2**63, str(2**63), [], {}):
            with self.subTest(kind=type(bad)):
                self.check_bad(s.index, [{"id": bad}], "id")

    def test_no_type_coercion_even_with_some_matches(self):
        self.p[0]["id"] = str(self.p[0]["id"])
        self.check_bad(s.visible, self.c, self.p)
        self.d[0]["children"][0]["modelId"] = str(self.c[1]["modelId"])
        self.check_bad(s.scope, self.c, self.d)
        self.check_bad(s.index, [{"id": 2}, {"id": "2"}], "id")

    def test_empty_and_disjoint(self):
        for a in ([], None, {}, [None], [{}]):
            self.check_bad(s.scope, a, self.d)
            self.check_bad(s.scope, self.c, a)
            self.check_bad(s.visible, self.c, a)
            self.check_bad(s.visible, a, self.p)
        self.check_bad(s.visible, self.c, self.p[-1:])
        self.d[0]["children"] = []
        self.check_bad(s.scope, self.c, self.d)

    def test_missing_and_duplicate_nodes(self):
        for i in range(5):
            c, d, p = fixture()
            target = [c, d, d[0]["children"], c[0]["enabledDepts"], p][i]
            target.append(deepcopy(target[0]))
            self.check_bad(s.visible if i == 4 else s.scope, c, p if i == 4 else d)
        self.d[0]["children"].pop()
        self.check_bad(s.scope, self.c, self.d)
        self.p[0]["authorized"] = False
        self.p.append(dict(self.p[0], authorized=True))
        self.check_bad(s.visible, self.c, self.p)

    def test_mapping_must_close_in_both_directions(self):
        for rows in ([{"deptId": 99}], [{"deptId": "7"}], [], None, [{}], [{"deptId": 8}]):
            self.c[0]["enabledDepts"] = rows
            self.check_bad(s.scope, self.c, self.d)

    def test_counts_and_metadata(self):
        for field, value in (("enabledModelCount", True), ("enabledModelCount", 0),
                             ("companyEnabledModelCount", 1), ("companyEnabledModelCount", 2.0)):
            c, d, _ = fixture()
            d[0][field] = value
            self.check_bad(s.scope, c, d)
        for field, value in (("enterpriseEnabled", False), ("deptEnabled", 0), ("modelId", None),
                             ("modelCode", "other"), ("capability", "TEXT"), ("modelName", "")):
            c, d, _ = fixture()
            d[0]["children"][0][field] = value
            self.check_bad(s.scope, c, d)

    def test_no_imputed_control(self):
        for positive in (True, False):
            for row in self.c:
                row["enabledDepts"] = [{"deptId": 7}, {"deptId": 8}] if positive else []
            for dept in self.d:
                dept["enabledModelCount"] = 2 if positive else 0
                for child in dept["children"]:
                    child["deptEnabled"] = positive
            self.assertEqual(s.scope(self.c, self.d)["controls"],
                             "missing_negative" if positive else "missing_positive")

    def test_visible_independent_populations(self):
        r = s.visible(self.c, self.p)
        self.assertEqual((r["matches"], r["personal_only"], r["company_only"]), (2, 1, 0))
        self.assertEqual(r["matched_enterprise"], {"true": 2, "false": 0})
        self.assertEqual(r["matched_authorized"], {"true": 1, "false": 1})
        self.assertEqual(r["authorized"], {"true": 1, "false": 2})
        self.assertTrue(r["company_first_in_personal"] and r["personal_first_in_company"])
        self.p[0]["authorized"] = False
        self.assertEqual(s.visible(self.c, self.p)["authorized_controls"], "missing_positive")
        r = s.visible(self.c, self.p[1:])
        self.assertEqual((r["tx_coverage"], r["matches"], r["company_only"]), ("partial", 1, 1))
        self.assertNotIn("Model", json.dumps(r))

    def test_invalid_values_including_unmatched(self):
        for field, value in (("authorized", None), ("authorized", "false"), ("status", "unknown"),
                             ("authorized", 1), ("modelName", "   "), ("modelCode", None)):
            p = deepcopy(self.p)
            p[-1][field] = value
            self.check_bad(s.visible, self.c, p)
        self.p[1]["modelName"] = "not the same"
        self.check_bad(s.visible, self.c, self.p)
        del self.c[0]["enterpriseEnabled"]
        self.check_bad(s.visible, self.c, fixture()[2])
        self.check_bad(s.scope, self.c, self.d)

    def test_inconsistent_enterprise_even_with_forged_count(self):
        self.d[0]["children"][0]["enterpriseEnabled"] = False
        self.d[0]["companyEnabledModelCount"] = 1
        self.check_bad(s.scope, self.c, self.d)


class FakeConnection:
    def __init__(self, change=None):
        self.change = change
        self.calls = []
        self.closed = False

    def request(self, method, path, body, headers):
        self.calls.append((method, path, json.loads(body) if body else None, "Authorization" in headers))

    def getresponse(self):
        n = len(self.calls)
        c, d, p = fixture()
        data = {1: {}, 2: None, 3: {"canLogin": True},
                4: dict(role="ENTERPRISE_ADMIN", status="NORMAL", phone="synthetic", companyId=5, deptId=7),
                13: p}.get(n, c if n % 2 else d)
        payload = dict(code=200, data=data)
        if n == 2:
            payload.update(msg="操作成功", token="synthetic")
        status = self.change(n, payload) if self.change else 200
        response = io.BytesIO(json.dumps(payload).encode())
        response.status = status
        response.headers = Message()
        response.headers["Content-Type"] = "application/json;charset=utf-8"
        return response

    def close(self):
        self.closed = True


class Guardrails(unittest.TestCase):
    def run_fake(self, client, report):
        with patch.object(live, "login_body", return_value={}):
            live.run_session(client, ("synthetic", ""), report)

    def test_one_login_nine_metadata_requests_reused_tx(self):
        client, report = FakeConnection(), dict(requests=[], checks={})
        self.run_fake(client, report)
        self.assertTrue(client.closed)
        self.assertEqual(list(report["checks"]), ["TX", "ALI", "VOL", "DX", "VISIBLE"])
        self.assertEqual(len(client.calls), 13)
        self.assertNotIn("synthetic", json.dumps(report))
        self.assertEqual([i[3] for i in client.calls], [False]*2 + [True]*11)
        self.assertEqual([i[2] for i in client.calls[4:12]],
                         [{"cloudVendor": v} for v in ("TENCENT_CLOUD", "ALIYUN", "VOLCENGINE",
                                                        "DOUXIANG_TECH") for _ in range(2)])
        self.assertEqual([i[1].rsplit("/", 2)[-2] for i in client.calls[4:12]], ["company", "dept"]*4)
        self.assertEqual(client.calls[-1][:3],
                         ("GET", "/model-hub-api/admin-api/enterprise/my-api/model/list", None))

    def test_stop_without_redirect_retry_or_reuse(self):
        for stop in range(1, 14):
            client = FakeConnection(lambda n, obj: 307 if n == stop else 200)
            report = dict(requests=[], checks={})
            with self.assertRaises(s.Blocked):
                self.run_fake(client, report)
            self.assertTrue(client.closed)
            self.assertEqual(len(client.calls), stop)

    def test_malformed_predecessor_stops_before_next_view(self):
        for stage, changes in [(2, dict(token=" ")), (2, dict(code="200")), (3, dict(data={"canLogin": 1})),
                               (4, dict(data={})), (5, dict(data=[])), (6, dict(data=None))]:
            def mutate(n, payload):
                if n == stage:
                    payload.update(changes)
                return 200
            client = FakeConnection(mutate)
            with self.assertRaises(s.Blocked):
                self.run_fake(client, dict(requests=[], checks={}))
            self.assertEqual(len(client.calls), stage)
            self.assertTrue(client.closed)

    def test_projection(self):
        payload = json.dumps({"code": 200, "data": [{"id": 2**53+1, "other": "unrelated"}]}).encode()
        self.assertEqual(live.project(payload, "personal"), [{"id": 2**53+1}])
        for raw in (b'{"code":200,"code":200,"data":[]}', b'{"code":200.0,"data":[]}',
                    b'{"code":true,"data":[]}', b'{"code":200,"data":null}'):
            with self.assertRaises(s.Blocked):
                live.project(raw, "personal")


if __name__ == "__main__":
    unittest.main()
