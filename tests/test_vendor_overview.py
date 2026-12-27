"""In-memory fixtures only. No login, requests, environment or available session."""
import json
import unittest
from copy import deepcopy

from keywords.vendor_overview import (AMOUNTS, MONTH, OVERVIEW, VENDORS, OverviewStop, diagnose,
                                      project_response, query)
from core.vendor_overview import check_schema, run_overview, verified_overview, HERE


TX, ALI = VENDORS.values()


def fixture(vendor=TX):
    row = dict(billMonth=MONTH, platform=1, platformName="区平台", settled=False,
               platformCost=0.1, vendorCost=0.3, costDiff=0.2, minimumRevenue=0,
               reconStatus="HAS_DIFF")
    return {"code": 200, "data": dict(row, connected=True, monthRows=[row],
                                      cloudVendor=vendor, batchNo="discard_me")}


def check(doc, http=200):
    return diagnose(http, project_response(json.dumps(doc)), TX)


class OverviewCases(unittest.TestCase):
    def test_original_cases_and_request_order(self):
        calls, results = [], {}

        def offline(method, path, filters):
            calls.append((method, path, filters))
            return 200, project_response(json.dumps(fixture(filters["cloudVendor"])))

        cases = verified_overview()
        run_overview(offline, cases, results)
        self.assertEqual(calls, [("POST", OVERVIEW, {"cloudVendor": v, "platform": 1,
                                                     "billMonth": "2026-12"}) for v in (TX, ALI)])
        self.assertEqual(tuple(results), ("API-RV-O-TX", "API-RV-O-ALI"))
        for result in results.values():
            self.assertTrue(result["legacy"] and result["strict"])
            self.assertEqual(result["sample"], "matched")
            self.assertTrue(result["card"]["formula"] and result["row"]["formula"])
            self.assertTrue(all(result["rawEqual"].values()))
            self.assertFalse(result["originalBillVerified"])
        with self.assertRaises(OverviewStop):
            run_overview(offline, cases, results)
        self.assertEqual(len(calls), 2)

    def test_contract_drift(self):
        source, = HERE.parent.glob("*.swagger.json")
        spec = json.loads(source.read_text(encoding="utf-8-sig"))
        spec["definitions"]["OpsPeriodReconOverviewResponse"]["properties"]["vendorCost"]["description"] = ""
        with self.assertRaises(OverviewStop):
            check_schema(spec)

    def test_scope_guard_before_request(self):
        cases = verified_overview()
        for field, value in (("platform", True), ("billMonth", "2026-11"),
                             ("cloudVendor", TX), ("keyword", "")):
            bad = deepcopy(cases)
            bad["API-RV-O-ALI"][field] = value
            with self.assertRaises(OverviewStop):
                run_overview(lambda *a: self.fail("unexpected call"), bad, {})
        with self.assertRaises(OverviewStop):
            query("unknown")

    def test_stop_on_business_error_or_redirect(self):
        for http, code in ((302, 200), (403, 200), (200, "200"), (200, 200.0),
                           (200, None), (200, False), (200, 429)):
            results = {}
            with self.assertRaises(OverviewStop):
                run_overview(lambda *a: (http, {"code": code}), verified_overview(), results)
            self.assertEqual(list(results), ["API-RV-O-TX"])

    def test_dimension_diagnostics_independent(self):
        doc = fixture()
        del doc["data"]["cloudVendor"]
        doc["data"].update(billMonth=None, platform="1")
        out = check(doc)
        self.assertFalse(out["legacy"] or out["strict"])
        self.assertFalse(any(out["card"]["matches"].values()))
        self.assertTrue(out["card"]["platformTextOne"])
        self.assertEqual([out["card"]["types"][k] for k in ("cloudVendor", "billMonth", "platform")],
                         ["missing", "null", "string"])
        self.assertEqual(out["sample"], "unconfirmed")
        self.assertTrue(all(out["row"]["matches"].values()))

    def test_missing_platform_does_not_mean_all_or_match(self):
        results = {}

        def offline(method, path, filters):
            doc = fixture(filters["cloudVendor"])
            for item in (doc["data"], doc["data"]["monthRows"][0]):
                del item["platform"]
                del item["platformName"]
            return 200, project_response(json.dumps(doc))

        run_overview(offline, verified_overview(), results)
        self.assertEqual(tuple(results), tuple(VENDORS))
        for result in results.values():
            self.assertFalse(result["legacy"] or result["strict"])
            self.assertEqual(result["sample"], "unconfirmed")
            self.assertTrue(all(result["rawEqual"].values()))
            for section in ("card", "row"):
                self.assertEqual(result[section]["types"]["platform"], "missing")
                self.assertEqual(result[section]["types"]["platformName"], "missing")
                self.assertFalse(result[section]["matches"]["platform"])

    def test_legacy_equality_and_boolean_gate(self):
        for value in (True, 1.0):
            doc = fixture()
            doc["data"]["platform"] = value
            out = check(doc)
            self.assertTrue(out["legacy"])
            self.assertFalse(out["strict"])
        for value in (None, 0, "", "false", False):
            doc = fixture()
            doc["data"]["connected"] = value
            out = check(doc)
            self.assertEqual(out["legacy"], value is False)
            self.assertEqual(out["strict"], value is False)

    def test_no_row_or_wrong_row(self):
        doc = fixture()
        del doc["data"]["monthRows"]
        self.assertEqual(check(doc)["rowsType"], "missing")
        for rows, expected in ((None, "unavailable"), ([], "no_rows"), ([{}]*2, "multiple"),
                               ([None], "invalid_row"), ([{"platform": 2}], "unconfirmed")):
            doc["data"]["monthRows"] = rows
            self.assertEqual(check(doc)["sample"], expected)
        self.assertEqual(check({"code": 200, "data": None})["dataType"], "null")

    def test_exact_decimal_and_text_never_overrides_types(self):
        doc = fixture()
        doc["data"].update(vendorCost="0.300", minimumRevenue=999)
        result = check(doc)
        self.assertFalse(result["card"]["numeric"]["vendorCost"])
        self.assertTrue(result["card"]["formula"])
        self.assertTrue(result["rawEqual"]["vendorCost"])
        self.assertFalse(result["rawEqual"]["minimumRevenue"])
        doc["data"]["costDiff"] = "0.20000000000000000000000000000000001"
        self.assertFalse(check(doc)["card"]["formula"])
        raw = b'{"code":200,"data":{"vendorCost":9007199254740993.1,"platformCost":9007199254740993,"costDiff":0.1}}'
        self.assertTrue(diagnose(200, project_response(raw), TX)["card"]["formula"])

    def test_missing_empty_and_zero_are_distinct(self):
        doc = fixture()
        del doc["data"]["platformCost"]
        doc["data"].update(vendorCost="", costDiff=" ", minimumRevenue=None)
        result = check(doc)
        self.assertEqual([result["card"]["types"][k] for k in AMOUNTS],
                         ["missing", "empty", "blank", "null"])
        self.assertIsNone(result["card"]["formula"])
        self.assertTrue(all(x is None for x in result["rawEqual"].values()))
        self.assertEqual(result["row"]["amountClass"]["minimumRevenue"], "zero")

    def test_no_leak_or_ambiguous_json(self):
        for raw in ('{"code":200,"code":201}', '{"data":{"platformCost":NaN}}', 'not_json'):
            with self.assertRaises(OverviewStop):
                project_response(raw)
        doc = fixture()
        doc["data"].update(reconStatus="discard_me", cloudVendor="discard_me",
                           platformCost="discard_me", platformName="discard_me")
        self.assertNotIn("batchNo", project_response(json.dumps(doc))["data"])
        self.assertNotIn("discard_me", json.dumps(check(doc)))
