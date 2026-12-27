"""Explicit offline contract tests. No HTTP, credentials, fixtures or engine logs."""
from inspect import signature
from pathlib import Path
from functools import lru_cache
import hashlib
import json
import re

import yaml
from jsonpath_ng.ext import parse

from core.yaml_runner import discover_cases, load_case
from keywords.library import KeywordLibrary
from keywords.model_scenes import ModelAssertions, SOURCES
from keywords import ops_scenes
from keywords import link_scenes

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "tests" / "testcases" / "token_readonly"
MODULES = ("运营端", "企业端", "政府端", "冒烟场景", "回归场景")
ALLOWED = {"send_get", "send_post", "assert_status", "assert_gt", "assert_jsonpath", "extract"}
MODEL_ONLY = {"listed_inventory", "company_models", "normal_catalog", "assert_cross",
              "bind_department", "require_department_grant", "assert_checked", "match_personal"}


def verify_model_scene(path, spec, *, ops=False, links=False):
    """Pin the reviewed plans and each request source. No new verbs in other cases."""
    if not __debug__:
        raise RuntimeError("optimized mode is not permitted")
    assert not path.is_symlink()
    assert path.parent.resolve() == (ROOT / "回归场景").resolve()
    sources = link_scenes.SOURCES if links else ops_scenes.SOURCES if ops else SOURCES
    assert tuple(spec["contract"]["前序"]) == sources[path.stem]
    filename = "manifest_ops_scenes.json" if ops else "manifest_model_scenes.json"
    if links:
        filename = "manifest_link_scenes.json"
    hashes = json.loads((HERE / filename).read_text("utf8"))
    assert hashes.keys() == sources.keys()
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == hashes[path.stem]
    assert json.dumps(spec, sort_keys=True) == json.dumps(yaml.safe_load(raw), sort_keys=True)
    for name in spec["contract"]["前序"]:
        operator = name in link_scenes.OPS_SOURCES if links else ops or name == "API-00-O-TX"
        role, group = ("ops", "运营端") if operator else ("enterprise", "企业端")
        expected = json.loads((HERE / ("manifest_" + role + ".json")).read_text("utf8"))
        src = ROOT / group / (name + ".yaml")
        assert not src.is_symlink() and hashlib.sha256(src.read_bytes()).hexdigest() == expected[name]
        load_checked(src)


@lru_cache(maxsize=1)
def swagger():
    path, = HERE.parent.glob("*.swagger.json")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_schema(verb, request, meta, steps):
    """Verify actual declared request parameters and referenced response fields offline."""
    doc = swagger()

    def schema(value):
        if "$ref" in value:
            return doc["definitions"][value["$ref"].split("/")[-1]]
        return value

    path = re.sub(r"\$\{\w+\}", "{id}", request["url"].split("/admin-api", 1)[1])
    if path == "/enterprise/dept/detail/{id}":
        path = path.replace("{id}", "{deptId}")
    operation = doc["paths"][path][verb[5:]]
    fields = {}
    params = request.get("json", request.get("params", {}))
    for item in operation["parameters"]:
        if item["in"] == "body":
            body = schema(item["schema"])
            fields.update(body["properties"])
            assert set(body.get("required", [])) <= set(params)
        elif item["in"] == "query":
            fields[item["name"]] = item
            assert not item.get("required") or item["name"] in params
        else:
            assert item["in"] == "path" and "{" + item["name"] + "}" in path
    for key, value in params.items():
        field = fields[key]
        if isinstance(value, str) and value.startswith("${"):
            continue
        assert not field.get("enum") or value in field["enum"]
        assert type(value) is {"integer": int, "string": str, "boolean": bool}[field["type"]]
    response = schema(operation["responses"]["200"]["schema"])["properties"]
    assert "code" in response
    if meta["响应"] == "page":
        assert "total" in response and params["pageNum"] == 1 and params["pageSize"] in (1, 10)
    data = response["data"]
    assert ("items" in data) == (meta["响应"] in ("page", "history", "array"))
    record = schema(data.get("items", data))["properties"]
    assert set(meta["必核字段"]) <= set(record)
    for step in steps[1:]:
        args = next(iter(step.values()))
        if isinstance(args, dict):
            selector = args.get("path", args.get("jsonpath", ""))
            if selector.startswith("$.data") and selector != "$.data":
                assert selector.split(".")[-1] in record


def load_checked(path):
    spec = load_case(str(path))
    body = spec["case"]
    meta = spec["contract"]
    assert path.stem == meta["编号"] and path.parent.name == meta["模块"]
    model = path.stem in SOURCES
    ops = path.stem in ops_scenes.SOURCES
    links = path.stem in link_scenes.SOURCES
    if model or ops or links:
        verify_model_scene(path, spec, ops=ops, links=links)
    library = ops_scenes.OpsAssertions if ops else ModelAssertions if model else KeywordLibrary
    if links:
        library = link_scenes.LinkAssertions
    assert body["name"].startswith(path.stem + "｜") and body["description"]
    steps = body["steps"]
    assert steps and all(isinstance(step, dict) and len(step) == 1 for step in steps)
    for step in steps:
        verb, args = next(iter(step.items()))
        assert (verb in ALLOWED or (model and verb in MODEL_ONLY) or (ops and verb in ops_scenes.METHODS)
                or (links and verb in link_scenes.METHODS))
        call = signature(getattr(library, verb))
        if isinstance(args, dict):
            call.bind(None, **args)
        else:
            call.bind(None, args)
        if verb in ("assert_gt", "assert_jsonpath", "extract"):
            parse(args.get("path") or args["jsonpath"])
    sends = [s for s in steps if next(iter(s)).startswith("send_")]
    if meta["模块"] in MODULES[:3]:
        assert len(sends) == 1 and sends[0] is steps[0]
        verb, request = next(iter(sends[0].items()))
        assert request["url"].startswith("${base_url}/admin-api/")
        assert set(request) <= {"url", "headers", "json", "params"}
        assert ("params" not in request if verb == "send_post" else "json" not in request)
        if meta["响应"] == "login":
            assert request["json"] == {"username": "${admin_username}", "password": "${admin_password}", "code": ""}
        else:
            assert request["headers"] == {"Authorization": "Bearer ${session_token}"}
            check_schema(verb, request, meta, steps)
        assert steps[1] == {"assert_status": 200}
        assert steps[2] == {"assert_jsonpath": {"path": "$.code", "expected": 200}}
        for id_ in meta["前序"]:
            assert (path.parent / (id_ + ".yaml")).is_file()
    else:
        assert not sends
        if meta["模块"] == "冒烟场景":
            # Preserve signed YAML's original reference, resolve the relocated document.
            assert meta["原步骤"] == f"tests/token_readonly/source/{path.stem}.md"
            originals = json.loads((HERE.parent / "tests/original_steps.json").read_bytes())
            assert originals[meta["原步骤"]].strip()
        spans = meta["复用区间"]
        assert [s["来源"] for s in spans] == meta["前序"]
        defined = set()
        offset = 0
        for span in spans:
            source = span["来源"]
            matches = [ROOT / group / (source + ".yaml") for group in MODULES[:3]]
            source_file, = [f for f in matches if f.is_file()]
            assert span["起"] == offset + 1 and offset + 2 < span["止"] <= len(steps)
            subset = steps[offset:span["止"]]
            assert subset[:2] == load_case(str(source_file))["case"]["steps"][1:3]
            for step in subset:
                refs = set(re.findall(r"\$\{(\w+)\}", str(step)))
                assert refs <= defined
                if "extract" in step:
                    defined.add(step["extract"]["name"])
            offset = span["止"]
        assert offset == len(steps)
    return spec


def verified(group, filename):
    hashes = json.loads((HERE / filename).read_text(encoding="utf8"))
    paths = [ROOT / group / (name + ".yaml") for name in hashes]
    assert sorted(paths) == sorted(Path(p) for p in discover_cases(str(ROOT / group)))
    result = {}
    for path in paths:
        assert path.parent == ROOT / group and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == hashes[path.stem]
        spec = load_checked(path)
        assert set(spec["contract"]["前序"]) <= set(result)
        result[path.stem] = spec
    return result


FILES = [Path(f) for group in MODULES for f in discover_cases(str(ROOT / group))]
