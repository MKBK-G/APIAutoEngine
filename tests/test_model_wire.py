"""Offline regression. No transport or fixture is created by these tests."""
import json
import unittest

import pytest

from keywords.model_wire import MAX_ID, PAGE, PREFIX, VENDORS, ModelWireKeywords, WireBlocked, path_segment
from core.model_wire import CASES, ROOT, check_contract, load_wire_cases, run_wire_case


@pytest.mark.parametrize("key", VENDORS, ids=["API-00-O-WIRE-" + key for key in VENDORS])
def test_wire_case_contract(key):
    """Collect new IDs explicitly. Legacy inputs and failed dependencies remain separate."""
    case = load_wire_cases()[key]
    sources = ["API-00-O-" + key, "API-00-O-" + key + "-DETAIL"]
    assert case["contract"]["历史参照"] == sources
    assert all((CASES.parent / (name + ".yaml")).is_file() for name in sources)
    assert case["case"]["steps"][0]["listed_model_sample"]["cloudVendor"] == VENDORS[key]


class WireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_wire_cases()

    def setUp(self):
        self.reset_sample()

    def reset_sample(self):
        self.record = dict(id="9007199254740993", cloudVendor=VENDORS["TX"], status="LISTED",
                           modelName="fixture_name", modelCode="fixture_code", capability="TEXT")
        self.rows = [self.record]
        self.detail = dict(self.record, billingMode="TOKEN_FIXED_UNIT_PRICE")
        self.calls = []
        self.used = set()
        self.http = [200, 200]
        self.code = [200, 200]

    def exchange(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if method == "POST":
            return self.http[0], dict(code=self.code[0], data=self.rows, total=len(self.rows))
        return self.http[1], dict(code=self.code[1], data=self.detail)

    def run_sample(self, key="TX"):
        return run_wire_case(key, self.cases[key], self.exchange, self.used)

    def test_all_four_native_yaml_cases_and_exact_paths(self):
        self.assertEqual(list(self.cases), ["TX", "ALI", "VOL", "DX"])
        for key, vendor in VENDORS.items():
            self.reset_sample()
            self.record["cloudVendor"] = self.detail["cloudVendor"] = vendor
            report = self.run_sample(key)
            self.assertEqual(self.calls, [
                ("POST", PAGE, {"pageNum": 1, "pageSize": 10, "cloudVendor": vendor, "status": "LISTED"}),
                ("GET", PREFIX + "9007199254740993", None)])
            self.assertEqual(report["functional"], "pass")
            self.assertFalse(report["listStrict"])
            self.assertFalse(report["detailStrict"])
            self.assertTrue(all(report["matches"].values()))
            for marker in ("fixture_name", "fixture_code", "9007199254740993"):
                self.assertNotIn(marker, json.dumps(report))

    def test_positive_int64_boundaries_and_mixed_types(self):
        for n in (1, 2**53 + 1, MAX_ID):
            self.assertEqual(path_segment(n), str(n))
            self.assertEqual(path_segment(str(n)), str(n))
        self.detail["id"] = int(self.record["id"])
        out = self.run_sample()
        self.assertTrue(out["detailStrict"])
        self.assertFalse(out["listStrict"])
        self.assertEqual(out["functional"], "pass")

    def test_invalid_path_never_issues_get_or_uses_another_row(self):
        for bad in (None, True, False, {}, [], 0, -1, 1.0, MAX_ID + 1, str(MAX_ID + 1),
                    "01", "0", "01/2", "+1", "-1", "1.0", "1e2", "١", "１", "", " 1",
                    "1\n", "1?x", "1#x", "1%2f", "../1", "9" * 80):
            self.calls.clear()
            self.rows = [dict(self.record, id=bad), self.record]
            self.assertEqual(self.run_sample()["functional"], "blocked")
            self.assertEqual(len(self.calls), 1)

    def test_empty_duplicate_or_incomplete_samples(self):
        for rows in ([], [self.record, dict(self.record, id=int(self.record["id"]))],
                     [dict(self.record, modelName=" ")], [dict(self.record, modelCode=None)]):
            self.calls.clear()
            self.rows = rows
            self.assertEqual(self.run_sample()["functional"], "blocked")
            self.assertEqual(len(self.calls), 1)

    def test_whole_page_filter_and_single_use(self):
        self.rows.append(dict(self.record, id="2", status="UNLISTED"))
        self.assertEqual(self.run_sample()["reason"], "filter_mismatch")
        self.assertEqual(len(self.calls), 1)
        self.rows.pop()
        self.run_sample()
        self.assertEqual(self.run_sample()["reason"], "duplicate_id")
        self.assertEqual([m for m, _, _ in self.calls].count("GET"), 1)

    def test_http_and_business_gates(self):
        for index in (0, 1):
            for http, code in ((302, 200), (200, "200"), (200, 200.0), (200, None), (403, 403)):
                self.reset_sample()
                self.http[index], self.code[index] = http, code
                self.assertEqual(self.run_sample()["functional"], "fail")
                self.assertEqual(len(self.calls), index + 1)

    def test_detail_identity_and_metadata(self):
        for field in self.detail:
            self.reset_sample()
            self.detail[field] = "2" if field == "id" else ""
            self.assertEqual(self.run_sample()["functional"], "fail")
            self.assertEqual(len(self.calls), 2)

    def test_no_direct_get_and_no_mutation(self):
        kw = ModelWireKeywords(VENDORS["TX"], self.exchange, set(), {})
        with self.assertRaises(WireBlocked):
            kw.same_model_detail()
        with self.assertRaises(WireBlocked):
            kw.listed_model_sample(status="UNLISTED")
        self.assertFalse(self.calls)

    def test_schema_change_stops_before_network(self):
        spec = json.loads(next(ROOT.glob("*.swagger.json")).read_text(encoding="utf-8-sig"))
        spec["definitions"]["OpsModelPriceConfig"]["properties"]["apiKey"] = {"type": "string"}
        with self.assertRaises(WireBlocked):
            check_contract(spec)
        self.assertFalse(self.calls)
