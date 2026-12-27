"""One opt-in DSH operations session. No network or DSH access on import."""
from contextlib import contextmanager
from decimal import Decimal
import gc
import hashlib
import json
import logging
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if not __package__:
    import site
    sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "UIAutoEngine")]
    sys.path.append(site.getusersitepackages())
    __package__ = "core"

from keywords.model_wire import PAGE, PREFIX as MODEL, path_segment
from keywords.vendor_overview import OVERVIEW
from core import cases
from core import history_link_live as auth
from core import model_wire
from keywords import ops_scenes as ops
from core import scenes
from core import vendor_overview
from keywords.model_scenes import Reply, strict_request
from core.model_scenes_live import ROLE, approved_site, metadata_request, review_schema, source_steps
from core.scope_supplement import require
from core.scope_supplement_live import PREFIX, login_body, stamp

LOG_PATH = "/ops/vendor-reconciliation/sync-records"
MODEL_FIELDS = "cloudVendor status id modelType modelCode capability effectiveDate"
CARD_FIELDS = "cloudVendor billMonth platform connected monthRows platformCost vendorCost costDiff"
PLAN = {**{name: ("POST", LOG_PATH, "cloudVendor billMonth status") for name in ops.LOG},
        **{name: ("POST", OVERVIEW, CARD_FIELDS) for name in ops.CARD},
        **{name: ("POST", PAGE, MODEL_FIELDS) for name in ops.LIST},
        **{name: ("GET", MODEL + "{id}", MODEL_FIELDS + " billingMode") for name in ops.DETAIL}}


def scene(name):
    return cases.ROOT / "回归场景" / (name + ".yaml")


def preflight(run):
    require(__debug__ and set(PLAN) == set().union(*ops.SOURCES.values()), "unapproved_plan")
    doc = cases.swagger()
    model_wire.check_contract(doc)
    vendor_overview.check_schema(doc)
    defs = doc["definitions"]
    sync = defs["OpsPeriodReconSyncRecordResponse"]["properties"]
    require(sync["billMonth"]["type"] == "string" and "SUCCESS" in sync["status"]["enum"]
            and set(ops.LOG.values()) <= set(sync["cloudVendor"]["enum"]), "log_contract")
    require(defs["OpsModelResponse"]["properties"]["effectiveDate"]["type"] == "string", "dates")
    for name in ops.SOURCES:
        cases.load_checked(scene(name))
    manifest = json.loads((HERE / "manifest_ops.json").read_text("utf8"))
    steps = {}
    for name, (verb, suffix, _) in {ROLE: ("GET", "/ops/company/statistics", ""), **PLAN}.items():
        path = cases.ROOT / "运营端" / (name + ".yaml")
        require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == manifest[name],
                "source_changed")
        case = cases.load_checked(path)["case"]["steps"]
        request = case[0]["send_" + verb.lower()]
        expected = None
        route = suffix
        if name in ops.DETAIL:
            route = MODEL + "$" + "{model_" + name.split("-")[-2] + "}"
        elif name != ROLE:
            expected = ops.request_for(name, run)
            if name in ops.CARD:
                expected["billMonth"] = "$" + "{month}"
        require(request["url"] == "$" + "{base_url}/admin-api" + route
                and strict_request(request.get("json", request.get("params")), expected), "template")
        schema = doc["paths"][suffix][verb.lower()]["responses"]["200"]["schema"]
        review_schema(doc, schema, set())
        if name in ops.LOG:
            require(schema.get("$ref") == "#/definitions/CommonPageOpsPeriodReconSyncRecordResponse"
                    and defs["CommonPageOpsPeriodReconSyncRecordResponse"]["properties"]["data"]
                    ["items"]["$ref"] == "#/definitions/OpsPeriodReconSyncRecordResponse", "log_response")
        steps[name] = case[1:]
    return steps


def project(source, raw):
    allowed = set(PLAN[source][2].split()) | {"code", "data", "total"}

    def select(pairs):
        data = {}
        for key, value in pairs:
            if key in allowed:
                require(key not in data, "duplicate_field")
                data[key] = value
        return data

    def reject(_):
        raise ValueError("non_json_number")

    body = json.loads(raw, object_pairs_hook=select, parse_float=Decimal, parse_constant=reject)
    require(type(body) is dict and type(body.get("code")) is int and body["code"] == 200
            and body.get("data") is not None, "invalid_response")
    return body


def exchange(conn, token, record, name, params):
    method, path, _ = PLAN[name]
    payload = None
    if name in ops.DETAIL:
        path = MODEL + path_segment(params["id"])
    else:
        payload = json.dumps(params, ensure_ascii=True).encode("ascii")
    require(token, "session")
    record["stage"] = name
    trace = {"step": name, "time": stamp()}
    record["requests"].append(trace)
    conn.request(method, PREFIX + path, body=payload,
                 headers={"Authorization": "Bearer " + token, "Accept": "application/json",
                          "Content-Type": "application/json"})
    with conn.getresponse() as response:
        trace["http"] = response.status
        require(response.status == 200 and response.headers.get_content_type() == "application/json",
                "transport")
        raw = response.read(4_194_305)
        require(len(raw) <= 4_194_304, "response_limit")
        return response.status, project(name, raw)


@contextmanager
def private_session(source, site, record):
    from runtime_inputs import ROLES, use_runtime
    require(not record, "session_reuse")
    record.update(stage="input", requests=[], verified=False)
    conn = token = None

    def login(username, password):
        nonlocal conn, token
        require(conn is None, "single_session")
        conn = auth.connect(site)
        public = auth.call(conn, record, "public")
        record["stage"] = "prepare_login"
        token = auth.call(conn, record, "login", login_body(public, (username, password)))
        require(auth.call(conn, record, "status", token=token).get("canLogin") is True, "login_status")

    try:
        refs = dict(zip(ROLES["ops"].names, (source.pop("username"), source.pop("password")), strict=True))
        use_runtime("ops", refs, login, environment="测试环境")
        http, info = metadata_request(conn, record, ROLE, None, token)
        require(all(type(info["data"].get(k)) is int and 0 <= info["data"][k] < 2**63 for k in
                    ("monthlyNewEntryCount", "pendingSelfApplyCount")), "role")
        role_path = cases.ROOT / "运营端" / (ROLE + ".yaml")
        source_steps(Reply(object(), ROLE, None, None, http, info),
                     cases.load_checked(role_path)["case"]["steps"][1:])
        record["verified"] = True
        del info
        yield lambda name, params: exchange(conn, token, record, name, params)
        record["stage"] = "complete"
    finally:
        token = None
        source.clear()
        if conn is not None:
            conn.close()
            conn = None
        gc.collect()
        record["released"] = stamp()


def run_batch(session, month, results=None):
    run = ops.Batch(month)
    templates = preflight(run)
    results = {} if results is None else results
    require(not results, "repeated_batch")
    previous = logging.root.manager.disable
    logging.disable(sys.maxsize)
    used = set()
    evidence = {}
    try:
        with session() as read:
            def capture(name, page=1, target=None):
                params = ops.request_for(name, run, page, target)
                tag = ("detail", path_segment(target)) if name in ops.DETAIL else (name, page)
                require(tag not in used, "replay")
                used.add(tag)
                status, body = read(name, params.copy())
                item = Reply(run, name, params, None, status, body)
                ops.validate(item, run, name, page, target)
                return item

            for name, (left, right) in ops.SOURCES.items():
                info = results[name] = {}
                if left in ops.LOG:
                    item = evidence[left] = capture(left)
                    rows, _ = ops.page_rows(item, run, left, 1)
                    source_steps(item, templates[left])
                    if (rows and all(r.get("cloudVendor") == ops.LOG[left] for r in rows)
                            and rows[0].get("billMonth") == month and rows[0].get("status") == "SUCCESS"):
                        evidence[right] = capture(right)
                else:
                    pages = evidence[left] = []
                    plan = ops.Selection(left, run, info)
                    while plan.more:
                        item = capture(left, page=len(pages)+1)
                        plan.add(item)
                        pages.append(item)
                        source_steps(item, templates[left] if plan.total else templates[left][:4])
                    details = evidence[right] = []
                    # Freeze both choices, including original JSON types, before the first GET.
                    targets = tuple(s.data["id"] for s in plan.samples()) if plan.first else ()
                    for target in targets:
                        details.append(capture(right, target=target))
                result = scenes.evaluate(scene(name), evidence, aligned=True, report=info)
                info["result"] = result
                evidence.clear()
        return results
    finally:
        used.clear()
        evidence.clear()
        logging.disable(previous)


def main():
    logging.disable(sys.maxsize)
    if not (__debug__ and sys.flags.isolated and sys.dont_write_bytecode and not sys.stdin.isatty()
            and sys.argv[1:] == ["--exclusive-ops-scenes-once"]):
        return 20
    source = {}
    summary = dict(session={}, results={}, stage="preflight")
    code = 23
    try:
        source = json.loads(sys.stdin.buffer.read(16_385))
        require(type(source) is dict and set(source) == {"origin", "username", "password"}, "input")
        site = approved_site(source.pop("origin"))
        month = stamp()[:7]
        run_batch(lambda: private_session(source, site, summary["session"]), month, summary["results"])
        summary["stage"] = "completed"
        code = 0 if all(x["result"] == "fragment-pass" for x in summary["results"].values()) else 1
    except Exception as exc:
        summary["stage"] = "session_stopped" if summary["session"] else "preflight_stopped"
        summary["error"] = type(exc).__name__
    finally:
        if type(source) is dict:
            source.clear()
        gc.collect()
        summary["released"] = stamp()
        print(json.dumps(summary, ensure_ascii=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
