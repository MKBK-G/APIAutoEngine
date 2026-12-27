"""Single opt-in run. The transport supplies the real checked YAML evaluator, never a substitute verdict."""
from collections import Counter
from contextlib import contextmanager
from decimal import Decimal
from datetime import date
import gc
import hashlib
import json
import logging
from pathlib import Path
import sys
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
if not __package__:
    # Direct launch is only via the local private pipe wrapper.
    import site
    sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "UIAutoEngine")]
    sys.path.append(site.getusersitepackages())
    __package__ = "core"

from keywords.model_wire import path_segment
from core import cases
from core import history_link_live as auth
from keywords import link_scenes as link
from core import scenes
from keywords.model_scenes import Reply, Failed, strict_request
from core.model_scenes_live import approved_site, ROLE, metadata_request, source_steps
from core.scope_supplement import Blocked, identifier, require
from core.scope_supplement_live import PREFIX, login_body, enterprise_input, stamp

BILL_FIELDS = "callTime callId modelType capability callStatus pointsConsumption settlementMethod companyId cloudVendor"
PAY_FIELDS = "rechargeRecordId companyId submissionSequence status rechargeAmount convertedPoints"
PLAN = {
    link.APPLY: ("POST", "/ops/companyEntryApply/page", "id companyId companyName auditStatus"),
    link.COMPANY: ("GET", "/ops/company/{id}", "id companyName auditStatus status"),
    link.PAID: ("GET", "/ops/rechargeRecord/page", PAY_FIELDS),
    link.DETAIL: ("GET", "/ops/rechargeRecord/detail", PAY_FIELDS),
    link.QUOTA: ("POST", "/enterprise/quota/dept/list",
                 "deptId companyId memberCount assignedPointsQuota assignedPointsQuotaUnlimited consumedPoints remainingPointsQuota"),
    **{n: ("GET", "/enterprise/model-call-record/page", BILL_FIELDS) for n in link.CALLS},
    **{n: ("GET", "/enterprise/costCenter/recharge/consumption/page", BILL_FIELDS) for n in link.COSTS},
    link.OPS: ("POST", "/ops/model-call-record/page", BILL_FIELDS + " id"),
}


def scene(name):
    return cases.ROOT / "回归场景" / (name + ".yaml")


def preflight():
    require(__debug__ and set(PLAN) | {link.CURRENT} == set().union(*link.SOURCES.values()), "plan")
    doc = cases.swagger()
    for name in link.SOURCES:
        cases.load_checked(scene(name))
    routes = {ROLE: ("GET", "/ops/company/statistics", ""),
              link.CURRENT: ("GET", "/enterprise/employee/current", ""), **PLAN}
    for name, (method, path, fields) in routes.items():
        ops = name in link.OPS_SOURCES or name == ROLE
        role, group = ("ops", "运营端") if ops else ("enterprise", "企业端")
        source = cases.ROOT / group / (name + ".yaml")
        manifest = json.loads((HERE / ("manifest_" + role + ".json")).read_text("utf8"))
        require(not source.is_symlink() and hashlib.sha256(source.read_bytes()).hexdigest() == manifest[name],
                "source_changed")
        template = cases.load_checked(source)["case"]["steps"][0]["send_" + method.lower()]
        suffix, expected = path, None
        if name == link.COMPANY:
            suffix = "/ops/company/$" + "{applied_company}"
        elif name == link.DETAIL:
            expected = {"rechargeRecordId": "$" + "{order}"}
        elif name == link.OPS:
            expected = dict(link.PAGE, cloudVendor="TENCENT_CLOUD", timeRange="LAST_7_DAYS")
        elif name != ROLE:
            expected = link.request_for(name, None if ops else 1)
        require(template["url"] == "$" + "{base_url}/admin-api" + suffix and
                strict_request(template.get("json", template.get("params")), expected), "source_filter")
        operation = doc["paths"][path][method.lower()]
        if name == link.OPS:
            payload, = [p["schema"] for p in operation["parameters"] if p["in"] == "body"]
            require(payload["$ref"] == "#/definitions/OpsModelCallRecordPageRequest", "query_contract")
            schema = doc["definitions"]["OpsModelCallRecordPageRequest"]
            props = schema["properties"]
            require(props["companyId"]["type"] == "integer" and props["companyId"]["format"] == "int64"
                    and props["callId"]["type"] == "string" and
                    set(schema.get("required", [])) <= set(link.request_for(name, 1, "fixture")),
                    "exact_scope")
        parent = operation["responses"]["200"]["schema"]["$ref"].split("/")[-1]
        data = doc["definitions"][parent]["properties"]["data"]
        target = data.get("items", data)["$ref"].split("/")[-1]
        declared = doc["definitions"][target]["properties"]
        optional = set()
        if name in link.CALLS or name in link.COSTS:
            optional = {"companyId", "cloudVendor"}
            if name in link.COSTS:
                optional.add("callStatus")
        elif name == link.OPS:
            optional = {"capability"}
        require(set(fields.split()) - optional <= declared.keys(), "response_contract")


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
        raise Blocked("non_json_number")

    body = json.loads(raw, object_pairs_hook=select, parse_float=Decimal, parse_constant=reject)
    require(type(body) is dict and type(body.get("code")) is int and body["code"] == 200
            and body.get("data") is not None, "invalid_response")
    return body


def exchange(conn, token, record, name, params):
    method, path, _ = PLAN[name]
    payload = None
    if name == link.COMPANY:
        path = "/ops/company/" + path_segment(params["id"])
    elif method == "GET":
        path += "?" + urlencode(params)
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
def private_session(role, source, site, report):
    require((role == "enterprise" and not report) or
            (role == "ops" and list(report) == ["enterprise"] and report["enterprise"].get("released")),
            "role_order")
    record = report[role] = dict(requests=[], stage="input", verified=False)
    token = conn = account = tenant = None
    requested = set()

    def login(username, password):
        nonlocal token, conn, account
        require(conn is None, "repeated_login")
        conn = auth.connect(site)
        public = auth.call(conn, record, "public")
        record["stage"] = "prepare_login"
        token = auth.call(conn, record, "login", login_body(public, (username, password)))
        require(auth.call(conn, record, "status", token=token).get("canLogin") is True, "login_status")
        if role == "enterprise":
            account = username

    def read(name, params):
        nonlocal account, tenant
        require((name in PLAN or name == link.CURRENT) and
                (name in link.OPS_SOURCES) == (role == "ops"), "wrong_role")
        require(record["verified"] or name == link.CURRENT, "unverified")
        target = owner = None
        if name == link.OPS:
            target, owner = params.get("callId"), params.get("companyId")
            require(type(owner) is int and sum(src == name for src, _ in requested) < 3, "exact_limit")
        elif name == link.COMPANY:
            target = params.get("id")
        elif name == link.DETAIL:
            target = params.get("rechargeRecordId")
        elif role == "enterprise":
            owner = tenant
        if name == link.CURRENT:
            require(params is None, "identity_request")
        else:
            require(strict_request(params, link.request_for(name, owner, target)), "unapproved_query")
        tag = (name, target if name == link.OPS else None)
        require(tag not in requested, "replay")
        requested.add(tag)
        if name != link.CURRENT:
            return exchange(conn, token, record, name, params)
        http, body = metadata_request(conn, record, name, None, token)
        data = body["data"]
        require(account and data.pop("phone", None) == account and data.get("role") == "ENTERPRISE_ADMIN"
                and data.get("status") == "NORMAL", "unverified_enterprise")
        tenant = data["companyId"]
        identifier(tenant, Counter())
        data.pop("deptId", None)
        account = None
        record["verified"] = True
        return http, body

    try:
        if role == "enterprise":
            login(*enterprise_input(source.pop("ref")))
        else:
            from runtime_inputs import ROLES, use_runtime
            refs = dict(zip(ROLES[role].names, (source.pop("username"), source.pop("password")), strict=True))
            try:
                use_runtime(role, refs, login, environment="测试环境")
            finally:
                refs.clear()
            http, info = metadata_request(conn, record, ROLE, None, token)
            require(all(type(info["data"].get(k)) is int and 0 <= info["data"][k] < 2**63 for k in
                        ("monthlyNewEntryCount", "pendingSelfApplyCount")), "ops_role")
            role_path = cases.ROOT / "运营端" / (ROLE + ".yaml")
            source_steps(Reply(object(), ROLE, None, None, http, info),
                         cases.load_checked(role_path)["case"]["steps"][1:])
            record["verified"] = True
            del info
        yield read
        record["stage"] = "complete"
    finally:
        token = account = tenant = None
        requested.clear()
        if conn is not None:
            conn.close()
            conn = None
        gc.collect()
        record["released"] = stamp()


def run_batch(session, today, results=None):
    """Validate all six plans before login. Only the checked YAML returns a pass."""
    marker = link.Batch(today)
    results = {} if results is None else results
    require(not results, "repeated_batch")
    previous = logging.root.manager.disable
    logging.disable(sys.maxsize)
    evidence, targets, seen = {}, {}, set()
    tenant = None

    def capture(name, target=None):
        nonlocal tenant
        owner = None if name in link.OPS_SOURCES and name != link.OPS else tenant
        params = None if name == link.CURRENT else link.request_for(name, owner, target)
        key = (name, target if name == link.OPS else None)
        require(key not in seen, "replay")
        seen.add(key)
        status, body = read(name, None if params is None else params.copy())
        if name == link.CURRENT:
            tenant = owner = body["data"]["companyId"]
        item = evidence[name] = Reply(marker, name, params, owner, status, body)
        link.validate(item, marker, name, owner, target)
        return item

    def finish(name):
        info = results[name] = {}
        info["result"] = scenes.evaluate(scene(name), evidence, aligned=True, report=info)
        for src in link.SOURCES[name]:
            if src != link.CURRENT:
                evidence.pop(src, None)

    def note(name, reason):
        results[name] = dict(functional="blocked", result="blocked", reason=reason, extracted=[])

    try:
        preflight()
        try:
            with session("enterprise") as read:
                who = capture(link.CURRENT).body["data"]
                require(who.get("role") == "ENTERPRISE_ADMIN" and who.get("status") == "NORMAL", "identity")
                identifier(tenant, Counter())
                try:
                    capture(link.QUOTA)
                except (Blocked, Failed):
                    pass
                finish(link.ZERO)
                for name, (cap, status) in link.BILL.items():
                    _, calls, cost, _ = link.SOURCES[name]
                    try:
                        left = capture(calls)
                        right = capture(cost)
                        anchors = link.call_index(left, cap, status, {}, "calls")
                        expenses = link.call_index(right, cap, None, {}, "costs")
                        target = link.match_pair(anchors, expenses, marker, {})
                        targets[name] = target["callId"]
                    except (Blocked, Failed):
                        finish(name)
        except Exception as exc:
            # The session must still close before any independent operations checks.
            for name in (link.ZERO, *link.BILL):
                if name not in results:
                    note(name, "enterprise_stopped_" + type(exc).__name__)
            targets.clear()
        if link.ZERO not in results:
            note(link.ZERO, "no_enterprise")
        counts = Counter(targets.values())
        with session("ops") as read:
            for name, selector, key in ((link.SAME, link.application, "companyId"),
                                        (link.ORDER, link.paid, "rechargeRecordId")):
                first, second = link.SOURCES[name]
                try:
                    choice = selector(capture(first), {})
                    capture(second, choice[key])
                except (Blocked, Failed):
                    pass
                finish(name)
            for name, target in targets.items():
                if counts[target] != 1:
                    note(name, "cross_capability_collision")
                    continue
                try:
                    capture(link.OPS, target)
                except (Blocked, Failed):
                    pass
                finish(name)
        return results
    finally:
        seen.clear()
        evidence.clear()
        targets.clear()
        logging.disable(previous)


def main():
    logging.disable(sys.maxsize)
    if not (__debug__ and sys.flags.isolated and sys.dont_write_bytecode and not sys.stdin.isatty()
            and sys.argv[1:] == ["--exclusive-link-scenes-once"]):
        return 20
    source = {}
    summary = dict(sessions={}, results={}, stage="preflight")
    code = 23
    try:
        source = json.loads(sys.stdin.buffer.read(16_385))
        require(type(source) is dict and set(source) == {"origin", "ref", "username", "password"}, "input")
        site = approved_site(source.pop("origin"))
        run_batch(lambda role: private_session(role, source, site, summary["sessions"]),
                  date.fromisoformat(stamp()[:10]), summary["results"])
        summary["stage"] = "completed"
        code = 0 if all(x["result"] == "fragment-pass" for x in summary["results"].values()) else 1
    except Exception as exc:
        summary["stage"] = "session_stopped" if summary["sessions"] else "preflight_stopped"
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
