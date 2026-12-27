"""Opt-in contract and case loader. No live transport, default credentials or fixture."""
import json
from pathlib import Path
import re

from core.yaml_runner import discover_cases, load_case, run_case
from keywords.model_wire import (ModelWireKeywords, PAGE, VENDORS, WireBlocked,
                                 list_filter, require)


ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests/testcases/token_readonly/运营端/独立详情"


def check_contract(doc):
    definitions = doc["definitions"]
    page = doc["paths"][PAGE]["post"]
    detail = doc["paths"]["/ops/model/{id}"]["get"]
    require(page["summary"] == "模型列表" and detail["summary"] == "查询模型详情", "operation")
    param, = detail["parameters"]
    require(param["in"] == "path" and param["name"] == "id" and param["required"] is True
            and param["type"] == "integer", "path_schema")
    body, = page["parameters"]
    require(body["in"] == "body" and body["schema"]["$ref"] == "#/definitions/OpsModelPageRequest",
            "page_schema")
    inputs = definitions["OpsModelPageRequest"]["properties"]
    require(all(inputs[k]["type"] == "integer" for k in ("pageNum", "pageSize")) and
            set(VENDORS.values()) <= set(inputs["cloudVendor"]["enum"]) and
            "LISTED" in inputs["status"]["enum"], "filters")
    model = definitions["OpsModelResponse"]["properties"]
    require(model["id"]["type"] == "integer" and model["id"]["format"] == "int64", "id_schema")
    require(all(model[k]["type"] == "string" for k in
                ("cloudVendor", "status", "modelName", "modelCode", "capability", "billingMode")),
            "model_fields")
    checked = set()

    def review(schema):
        if "$ref" in schema:
            ref = schema["$ref"]
            if ref not in checked:
                checked.add(ref)
                require(ref.startswith("#/definitions/"), "external_schema")
                review(definitions[ref.split("/")[-1]])
            return
        for key, sub in schema.get("properties", {}).items():
            require(not re.search(r"key|secret|password|credential|authorization|cookie|^token$|accessToken",
                                  key, re.I), "sensitive_schema")
            review(sub)
        if "items" in schema:
            review(schema["items"])

    for operation, wrapper in ((page, "CommonPageOpsModelResponse"), (detail, "CommonDataOpsModelResponse")):
        schema = operation["responses"]["200"]["schema"]
        require(schema["$ref"] == "#/definitions/" + wrapper, "response_schema")
        review(schema)
        fields = definitions[wrapper]["properties"]
        data = fields["data"]
        if operation is page:
            require(data["type"] == "array" and fields["total"]["type"] == "integer", "page_response")
            data = data["items"]
        require(fields["code"]["type"] == "integer" and data["$ref"] == "#/definitions/OpsModelResponse",
                "business_schema")


def load_wire_cases():
    swagger, = ROOT.glob("*.swagger.json")
    check_contract(json.loads(swagger.read_text(encoding="utf-8-sig")))
    paths = {Path(p).stem: Path(p) for p in discover_cases(str(CASES))}
    require(set(paths) == {"API-00-O-WIRE-" + key for key in VENDORS}, "case_set")
    result = {}
    for key, vendor in VENDORS.items():
        case_id = "API-00-O-WIRE-" + key
        path = paths[case_id]
        require(not path.is_symlink() and path.resolve().parent == CASES, "case_path")
        spec = load_case(str(path))
        steps = spec["case"]["steps"]
        require(spec["contract"]["编号"] == case_id and spec["case"]["name"].startswith(case_id + "｜"),
                "case_id")
        require(steps == [{"listed_model_sample": list_filter(vendor)}, "same_model_detail"], "steps")
        result[key] = spec
    return result


def run_wire_case(key, spec, exchange, used_paths):
    """An input failure blocks detail. Independent mismatches do not change type verdicts."""
    report = {"case": "API-00-O-WIRE-" + key, "functional": "blocked"}
    kw = ModelWireKeywords(VENDORS[key], exchange, used_paths, report)
    try:
        run_case(kw, spec)
    except WireBlocked as exc:
        report["reason"] = str(exc)
        if "detailHttp" in report or report["reason"] in ("filter_mismatch", "list_response", "invalid_paging"):
            report["functional"] = "fail"
    return report
