"""Explicit two-case adapter. No network, account, or report fallback."""
import hashlib
import json
from pathlib import Path

from core.yaml_runner import load_case
from keywords.vendor_overview import (AMOUNTS, DIMENSIONS, MONTH, OVERVIEW, VENDORS,
                                      diagnose, query, require)


HERE = Path(__file__).resolve().parent
SOURCES = HERE.parent / "tests" / "testcases/token_readonly/运营端"


def check_schema(spec):
    methods = spec["paths"][OVERVIEW]
    require(set(methods) == {"post"}, "method")
    op = methods["post"]
    require(op["summary"] == "L1 月度对账总览" and "截至昨天" in op["description"], "overview")
    param, = op["parameters"]
    require(param["in"] == "body" and param["schema"]["$ref"] ==
            "#/definitions/OpsPeriodReconQueryRequest", "body")
    wrapper = "CommonDataOpsPeriodReconOverviewResponse"
    require(op["responses"]["200"]["schema"]["$ref"] == "#/definitions/" + wrapper, "response")
    defs = spec["definitions"]
    request = defs["OpsPeriodReconQueryRequest"]["properties"]
    reply = defs[wrapper]["properties"]
    require(reply["code"]["type"] == "integer" and reply["data"]["$ref"] ==
            "#/definitions/OpsPeriodReconOverviewResponse", "envelope")
    card = defs["OpsPeriodReconOverviewResponse"]["properties"]
    row = defs["OpsPeriodReconMonthRowResponse"]["properties"]
    for fields in (request, card, row):
        require(fields["billMonth"]["type"] == "string" and
                fields["platform"]["type"] == "integer" and
                "1区平台" in fields["platform"]["description"], "scope")
        if fields is not row:
            require(fields["cloudVendor"]["type"] == "string" and
                    set(VENDORS.values()) <= set(fields["cloudVendor"]["enum"]), "vendor_enum")
    require(card["connected"]["type"] == "boolean" and card["monthRows"]["type"] == "array" and
            card["monthRows"]["items"]["$ref"] == "#/definitions/OpsPeriodReconMonthRowResponse"
            and "无数据为空" in card["monthRows"]["description"], "row_contract")
    for fields in (card, row):
        require(all(fields[k]["type"] == "number" and "（元）" in fields[k]["description"]
                    for k in AMOUNTS), "amount_contract")
        require("账单实付 − 平台统计" in fields["costDiff"]["description"] and
                fields["settled"]["type"] == "boolean", "formula")


def verified_overview():
    swagger, = HERE.parent.glob("*.swagger.json")
    check_schema(json.loads(swagger.read_text(encoding="utf-8-sig")))
    manifest = json.loads((HERE / "manifest_ops.json").read_text(encoding="utf8"))
    cases = {}
    for case, vendor in VENDORS.items():
        source = SOURCES / (case + ".yaml")
        require(not source.is_symlink() and hashlib.sha256(source.read_bytes()).hexdigest()
                == manifest[case], "reference_changed")
        doc = load_case(str(source))
        steps = doc["case"]["steps"]
        post = steps[0]["send_post"]
        expected = dict(query(vendor), billMonth="${month}")
        require(post["url"] == "${base_url}/admin-api" + OVERVIEW and
                post["json"] == expected and type(post["json"]["platform"]) is int, "source")
        require(steps[1:3] == [{"assert_status": 200},
                               {"assert_jsonpath": {"path": "$.code", "expected": 200}}]
                and steps[3:6] == [{"assert_jsonpath": {"path": "$.data." + k, "expected": expected[k]}}
                                   for k in DIMENSIONS]
                and steps[6:] == [{"extract": {"name": "observed", "jsonpath": "$.data"}}]
                and doc["contract"]["必核字段"] == ["connected"], "original_checks")
        cases[case] = dict(post["json"], billMonth=MONTH)
    return cases


def run_overview(exchange, cases, results):
    """One serial pass. A field discrepancy does not relax either vendor's checks."""
    require(not results and tuple(cases) == tuple(VENDORS), "one_pass")
    for case, vendor in VENDORS.items():
        params = cases[case]
        require(params == query(vendor) and type(params["platform"]) is int, "scope")
    for case, vendor in VENDORS.items():
        http, body = exchange("POST", OVERVIEW, dict(cases[case]))
        result = diagnose(http, body, vendor)
        results[case] = result
        require(http == 200 and result["code200"], "business_or_transport")
