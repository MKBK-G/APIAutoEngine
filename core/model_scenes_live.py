"""Single opt-in run. The transport supplies the real checked YAML evaluator, never a substitute verdict."""
from collections import Counter
from contextlib import contextmanager
from decimal import Decimal
import gc
import hashlib
import json
import logging
from pathlib import Path
import re
import sys
from urllib.parse import urlencode, urlsplit

HERE = Path(__file__).resolve().parent
if not __package__:
    # Direct launch is only via the local private pipe wrapper.
    import site
    sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "UIAutoEngine")]
    sys.path.append(site.getusersitepackages())
    __package__ = "core"

from core import history_link_live as auth
from keywords import model_scenes as m
from core.scope_supplement_live import PREFIX, login_body, enterprise_input, stamp
from core.scope_supplement import identifier, require

ROLE = "API-A-O-SCOPE"
ORDER = (m.CROSS, *("API-R-03M-" + code for code in m.scope.VENDORS), m.VISIBLE)
ROUTES = {
    ROLE: ("GET", "/ops/company/statistics", "monthlyNewEntryCount pendingSelfApplyCount"),
    m.OPS: ("POST", "/ops/model/page", "cloudVendor id modelCode capability status modelType effectiveDate"),
    m.CURRENT: ("GET", "/enterprise/employee/current", "companyId deptId role status phone"),
    m.PLAZA: ("GET", "/model-plaza/catalog",
              "capability modelCount models id modelCode status modelType cloudVendor effectiveDate authorized controlScope"),
    m.PERSONAL: ("GET", "/enterprise/my-api/model/list",
                 "id modelCode capability status modelType cloudVendor authorized effectiveDate"),
}
for source in m.VENDOR:
    dept = source.endswith("-DEPT")
    fields = ("modelId modelName modelCode capability enterpriseEnabled cloudVendor modelType "
              "effectiveDate deptId ")
    ROUTES[source] = ("POST", "/enterprise/model-scope/" + ("dept" if dept else "company") + "/list",
                      fields + ("children deptEnabled enabledModelCount companyEnabledModelCount" if dept
                                else "enabledDepts"))


def scene_path(name):
    from core import cases
    return cases.ROOT / "回归场景" / (name + ".yaml")


def review_schema(doc, schema, seen):
    if "$ref" in schema:
        ref = schema["$ref"]
        require(ref.startswith("#/definitions/"), "external_schema")
        if ref not in seen:
            seen.add(ref)
            review_schema(doc, doc["definitions"][ref.split("/")[-1]], seen)
        return
    for key, value in schema.get("properties", {}).items():
        require(not re.search(r"key|mask|secret|password|credential|authorization|cookie|^token$|accessToken",
                              key, re.I), "sensitive_response")
        review_schema(doc, value, seen)
    if "items" in schema:
        review_schema(doc, schema["items"], seen)


def preflight():
    from core import cases
    from core import model_wire
    require(__debug__ and set(ORDER) == m.SOURCES.keys(), "entry_plan")
    require(set(ROUTES) == {ROLE}.union(*m.SOURCES.values()), "source_plan")
    doc = cases.swagger()
    model_wire.check_contract(doc)
    for name in ORDER:
        cases.load_checked(scene_path(name))
    templates = {}
    for source, (method, suffix, _) in ROUTES.items():
        ops = source in (ROLE, m.OPS)
        role, folder = ("ops", "运营端") if ops else ("enterprise", "企业端")
        path = cases.ROOT / folder / (source + ".yaml")
        manifest = json.loads((HERE / ("manifest_" + role + ".json")).read_text("utf8"))
        require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == manifest[source],
                "source_manifest")
        steps = cases.load_checked(path)["case"]["steps"]
        template = steps[0]["send_" + method.lower()]
        expected = None if source == ROLE else m.request_for(source)
        require(template["url"] == "$" + "{base_url}/admin-api" + suffix and
                m.strict_request(template.get("json", template.get("params")), expected), "source_filter")
        response = doc["paths"][suffix][method.lower()]["responses"]["200"]["schema"]
        review_schema(doc, response, set())
        templates[source] = steps[1:]
    return templates


def source_steps(item, steps):
    """Execute the original source response steps without transport, logs or retained extracts."""
    from core import scenes
    kw = scenes._ReadAssertions()
    kw.ctx.last_response = item
    try:
        scenes.run_case(kw, {"steps": steps})
    finally:
        kw.ctx.last_response = None
        kw.ctx.variables.clear()


def run_batch(session, results=None):
    """One nonpersistent capture per source, data flow shared with the offline tests."""
    from core import scenes
    previous = logging.root.manager.disable
    logging.disable(sys.maxsize)
    evidence = {}
    results = {} if results is None else results
    marker, tenant = object(), None
    try:
        templates = preflight()

        def read_once(source, page=1):
            nonlocal tenant
            params = m.request_for(source, page)
            http, body = read(source, params.copy() if params else None)
            if source == m.CURRENT:
                account = body["data"]
                require(account.get("role") == "ENTERPRISE_ADMIN" and account.get("status") == "NORMAL",
                        "enterprise_identity")
                tenant = account.get("companyId")
                identifier(tenant, Counter())
            item = m.Reply(marker, source, params, tenant, http, body)
            m.validate_source(item, source, marker, tenant, page)
            if source != m.OPS:
                require(source not in evidence, "repeated_source")
                source_steps(item, templates[source])
                evidence[source] = item
            return item

        def evaluate(name):
            info = {}
            info["result"] = scenes.evaluate(scene_path(name), evidence, aligned=True, report=info)
            if "authorized" in info:
                flags = info.pop("authorized")
                info["authorized_counts"] = {"true": flags.count(True), "false": flags.count(False)}
            results[name] = info

        with session("ops") as read:
            pages = evidence[m.OPS] = []
            seen, total = set(), None
            while total is None or len(seen) < total:
                number = len(pages) + 1
                item = read_once(m.OPS, number)
                total = m.validate_page(item, marker, number, total, seen)
                if total:
                    source_steps(item, templates[m.OPS])
                pages.append(item)
            seen.clear()
        del read
        with session("enterprise") as read:
            read_once(m.CURRENT)
            read_once(m.PLAZA)
            # Establish all vendor claims before attributing a vendor-less catalog row.
            for name in ORDER[1:-1]:
                read_once(m.SOURCES[name][2])
            evaluate(m.CROSS)
            for name in ORDER[1:-1]:
                _, _, company, dept_source = m.SOURCES[name]
                if evidence[company].body["data"]:
                    read_once(dept_source)
                evaluate(name)
            read_once(m.PERSONAL)
            evaluate(m.VISIBLE)
        return results
    finally:
        evidence.clear()
        logging.disable(previous)


def project(source, raw):
    allowed = set(ROUTES[source][2].split()) | {"code", "data", "total"}

    def keep(pairs):
        out = {}
        for key, value in pairs:
            if key in allowed:
                require(key not in out, "duplicate_field")
                out[key] = value
        return out

    body = json.loads(raw, object_pairs_hook=keep, parse_float=Decimal)
    require(type(body) is dict and type(body.get("code")) is int and body["code"] == 200,
            "business_status")
    require(body.get("data") is not None, "data_missing")
    return body


def metadata_request(conn, record, source, params, token):
    method, path, _ = ROUTES[source]
    require(token, "not_authenticated")
    headers = {"Accept": "application/json", "Content-Type": "application/json",
               "Authorization": "Bearer " + token}
    data = None
    if method == "POST":
        data = json.dumps(params, ensure_ascii=True).encode("ascii")
    elif params:
        path += "?" + urlencode(params)
    record["stage"] = source
    event = dict(step=source, time=stamp())
    record["requests"].append(event)
    conn.request(method, PREFIX + path, body=data, headers=headers)
    with conn.getresponse() as response:
        event["http"] = response.status
        require(response.status == 200 and response.headers.get_content_type() == "application/json",
                "invalid_response")
        raw = response.read(4_194_305)
        require(len(raw) <= 4_194_304, "response_limit")
        return response.status, project(source, raw)


@contextmanager
def private_session(role, source, site, report):
    """No reusable session, redirects, retries, browser storage or cross-role authentication."""
    from core import cases
    from runtime_inputs import ROLES, use_runtime

    require((role == "ops" and not report) or
            (role == "enterprise" and list(report) == ["ops"] and report["ops"].get("released")),
            "role_order")
    record = report[role] = dict(requests=[], stage="input", verified=False)
    token = conn = account = None
    requested = set()

    def login(username, password):
        nonlocal conn, token, account
        require(conn is None, "already_started")
        conn = auth.connect(site)
        public = auth.call(conn, record, "public")
        record["stage"] = "auth_prepare"
        token = auth.call(conn, record, "login", login_body(public, (username, password)))
        require(auth.call(conn, record, "status", token=token).get("canLogin") is True,
                "not_login_enabled")
        if role == "enterprise":
            account = username

    def read(name, params):
        nonlocal account
        require(name in ROUTES and (name in (ROLE, m.OPS)) == (role == "ops"), "unexpected_source")
        page = params.get("pageNum") if name == m.OPS else 1
        require(type(page) is int and page >= 1 and
                m.strict_request(params, None if name == ROLE else m.request_for(name, page)),
                "unauthorized_parameters")
        require((name, page) not in requested, "request_replay")
        require(record["verified"] or name in (ROLE, m.CURRENT), "role_not_checked")
        requested.add((name, page))
        status, body = metadata_request(conn, record, name, params, token)
        if name == ROLE:
            info = body["data"]
            require(all(type(info.get(k)) is int and 0 <= info[k] < 2**63
                        for k in ("monthlyNewEntryCount", "pendingSelfApplyCount")), "ops_scope")
            record["verified"] = True
        elif name == m.CURRENT:
            info = body["data"]
            require(info.pop("phone", None) == account and account and info.get("role") == "ENTERPRISE_ADMIN"
                    and info.get("status") == "NORMAL", "enterprise_identity")
            identifier(info.get("companyId"), Counter())
            account = None
            record["verified"] = True
        return status, body

    try:
        if role == "ops":
            refs = dict(zip(ROLES[role].names, (source.pop("username"), source.pop("password")), strict=True))
            use_runtime(role, refs, login, environment="测试环境")
            http, info = read(ROLE, None)
            role_path = cases.ROOT / "运营端" / (ROLE + ".yaml")
            source_steps(m.Reply(object(), ROLE, None, None, http, info),
                         cases.load_checked(role_path)["case"]["steps"][1:])
        else:
            login(*enterprise_input(source.pop("ref")))
        yield read
        record["stage"] = "complete"
    finally:
        token = account = None
        if conn is not None:
            conn.close()
            conn = None
        requested.clear()
        gc.collect()
        record["released"] = stamp()


def approved_site(origin):
    text = Path("E:/Application/dsh-testbench/studio/playwright/engine-login.cjs").read_text("utf8")
    api, = re.findall("^const api='([^']+)'", text, re.M)
    url = urlsplit(origin)
    require(url.scheme == "https" and url.hostname and not url.username and not url.password
            and origin == "https://" + url.netloc and api == origin + PREFIX + "/", "site_mismatch")
    return url.hostname, url.port or 443


def main():
    logging.disable(sys.maxsize)
    if not (__debug__ and sys.flags.isolated and sys.dont_write_bytecode and not sys.stdin.isatty()
            and sys.argv[1:] == ["--exclusive-model-scenes-once"]):
        return 20
    source = {}
    summary = dict(sessions={}, results={}, stage="preflight")
    code = 23
    try:
        source = json.loads(sys.stdin.buffer.read(16_385))
        require(type(source) is dict and set(source) == {"origin", "ref", "username", "password"},
                "invalid_input")
        site = approved_site(source.pop("origin"))
        run_batch(lambda role: private_session(role, source, site, summary["sessions"]), summary["results"])
        summary["stage"] = "completed"
        code = 0 if all(v["result"] == "fragment-pass" for v in summary["results"].values()) else 1
    except Exception as exc:
        if summary["sessions"]:
            summary["stage"] = "session_stopped"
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
