"""Single opt-in serial history run. Never run from a test collector."""
from datetime import datetime
from decimal import Decimal
import hashlib
import http.client
import json
import logging
import os
from pathlib import Path
import ssl
import sys
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
if __package__:
    from core import history_link as h
    from core import scope_supplement_live as base
else:
    sys.path.insert(0, str(HERE))
    import history_link as h
    import scope_supplement_live as base

ROUTES = {
    "current": ("GET", "/enterprise/employee/current", "API-A-E"),
    "profile": ("GET", "/getInfo", None),
    "confirmed": ("GET", "/enterprise/costCenter/recharge/page", "API-02-E-CONFIRM"),
    "calls": ("GET", "/enterprise/model-call-record/page", "API-04T-E"),
    "cost": ("GET", "/enterprise/costCenter/recharge/consumption/page", "API-04T-E-COST"),
    "ops_calls": ("POST", "/ops/model-call-record/page", "API-04-O-TX"),
    "primary": ("GET", "/government/account/current-primary", "API-A-G"),
    "directory": ("GET", "/government/company/page", "API-05-G-PAGE"),
    "core": ("POST", "/government/dashboard/core-metrics", "API-05-G"),
    "by_company": ("POST", "/government/model-usage-statistics/company-usage-detail/page",
                   "API-05-G-USE-COMPANY"),
    "by_model": ("POST", "/government/model-usage-statistics/model-usage-detail/page",
                 "API-05-G-USE-MODEL"),
}
STEPS = {"enterprise": ("current", "profile", "confirmed", "calls", "cost"),
         "ops": ("ops_calls",),
         "government": ("primary", "directory", "core", "by_company", "by_model")}
TITLES = {"enterprise": "企业端", "ops": "运营端", "government": "政府端"}
CALL = "callTime modelType modelName settlementMethod pointsConsumption callId "
COUNTS = " ".join(h.BASE + h.EXTRA)
COLUMNS = {
    "current": "companyId companyName deptId role phone status",
    "profile": "companyId companyName user",
    "confirmed": "companyId companyName",
    "calls": CALL + COUNTS + " modelCode capability callStatus companyId companyName",
    "cost": CALL + "modelCode capability companyId",
    "ops_calls": CALL + COUNTS + " callStatus companyId companyName governmentId modelId cloudVendor",
    "primary": "loginPhone primaryAccount status governmentId governmentName permissionScope",
    "directory": "companyName companyId governmentId",
    "core": "tokenUsage totalTokenUsage aiTextTokenUsage",
    "by_company": "companyId companyName usage usageUnit pointsConsumption",
    "by_model": "modelId modelName cloudVendor capability usage usageUnit pointsConsumption callCompanyCount",
}


def preflight():
    import yaml
    for role, names in STEPS.items():
        manifest = json.loads((HERE / ("manifest_" + role + ".json")).read_text("utf8"))
        for name in names:
            method, route, ref = ROUTES[name]
            if ref is None:  # UI profile, separately approved for name only
                continue
            path = base.ROOT / "tests/testcases/token_readonly" / TITLES[role] / (ref + ".yaml")
            raw = path.read_bytes()
            h.require(not path.is_symlink() and hashlib.sha256(raw).hexdigest() == manifest[ref], "manifest")
            first = yaml.safe_load(raw)["case"]["steps"][0]["send_" + method.lower()]
            h.require(first["url"] == "$" + "{base_url}/admin-api" + route, "wrong_template")


def project(raw, kind):
    if kind in ("public", "login", "status"):
        return base.project(raw, kind)
    allowed = set(COLUMNS[kind].split()) | {"code", "data", "total"}

    def keep(items):
        result = {}
        for k, v in items:
            if k in allowed:
                h.require(k not in result, "duplicate_field")
                result[k] = v
        return result

    body = json.loads(raw, object_pairs_hook=keep, parse_float=Decimal)
    h.require(type(body) is dict and h.same(body.get("code"), 200), "business_code")
    h.require(kind == "profile" or body.get("data") is not None, "missing_data")
    return body


def call(connection, report, kind, params=None, token=None):
    if kind in ("public", "login", "status"):
        method, path = base.ROUTES[kind]
    else:
        method, path, _ = ROUTES[kind]
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if kind not in ("public", "login"):
        h.require(token, "no_login")
        headers["Authorization"] = "Bearer " + token
    body = None
    if method == "POST":
        body = json.dumps(params, ensure_ascii=True).encode("ascii")
    elif params:
        path += "?" + urlencode(params)
    report["stage"] = kind
    trace = {"step": kind, "time": base.stamp()}
    report["requests"].append(trace)
    connection.request(method, base.PREFIX + path, body=body, headers=headers)
    with connection.getresponse() as response:
        trace["http"] = response.status
        h.require(response.status == 200, "http_status")
        h.require(response.headers.get_content_type() == "application/json", "content_type")
        raw = response.read(2_097_153)
        h.require(len(raw) <= 2_097_152, "body_limit")
        data = project(raw, kind)
        trace["code"] = 200
        return data


def session(connection, role, pair, today, link, out):
    """No session object, token, account details or raw rows cross the role boundary."""
    token = None
    try:
        key = call(connection, out, "public")
        token = call(connection, out, "login", base.login_body(key, pair))
        h.require(call(connection, out, "status", token=token).get("canLogin") is True, "login_status")
        seq = iter(STEPS[role])

        def get(step, params=None):
            h.require(step in seq, "unexpected_or_repeated_step")
            if step in ("calls", "confirmed", "cost", "ops_calls", "directory", "by_model", "by_company"):
                h.require(params.get("pageNum") == params.get("pageSize") == 1, "not_minimal")
            return call(connection, out, step, params, token)

        if role == "ops":
            h.operator(get, link, out)
        elif role == "enterprise":
            h.enterprise(get, pair[0], today, link, out)
        elif role == "government":
            h.government(get, pair[0], today, link, out)
        out["stage"] = "complete"
    finally:
        token = None
        connection.close()


def read_pair(role, sources):
    if role == "enterprise":
        return base.enterprise_input(sources[0])
    h.require(role == "government", "no_verified_ops_provider")
    from PIL import Image
    if __package__:
        from core.login_input import use_input
    else:
        from login_input import use_input
    directory = Path(os.environ["APPDATA"]) / "orca/agent-session-attachments"
    enterprise, government = map(Path, sources)
    for path in (enterprise, government):
        h.require(path.is_absolute() and path.resolve(strict=True).parent.parent == directory.resolve()
                  and path.suffix.lower() == ".png" and not path.is_symlink(), "source_not_approved")
    h.require(not enterprise.samefile(government), "sources_not_separate")
    verified = []
    with base.recognizer() as read, Image.open(enterprise, formats=["PNG"]) as password_source, \
            Image.open(government, formats=["PNG"]) as primary_source:
        use_input("government", password_source, primary_source, read, verified.append)
    h.require(len(verified) == 1, "input_count")
    return verified.pop()


def connect(site):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_default_certs()
    h.require(tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED, "tls")
    connection = http.client.HTTPSConnection(*site, timeout=12, context=tls)
    connection.set_debuglevel(0)
    return connection


def serial(site, sources, today, emit):
    # No verified operator provider. No discovery or direct-pair fallback.
    # A future integration must use the accepted synchronous runtime callback
    # with both complete region readings, after separate authorization.
    link = {}
    try:
        for role in ("enterprise", "ops", "government"):
            out = dict(role=role, requests=[], stage="input")
            try:
                if role == "ops":
                    raise h.Blocked("no_verified_ops_provider")
                pair = read_pair(role, sources)
                try:
                    session(connect(site), role, pair, today, link, out)
                finally:
                    del pair
            except h.Blocked as exc:
                out["blocked"] = exc.args[0]
                if exc.args[0] in ("mismatch_companyId", "mismatch_companyName", "name_conflict"):
                    link["conflict"] = True
                if role == "ops" and out["requests"]:
                    link["conflict"] = True
            except Exception:
                out["blocked"] = "stopped"
                if role == "ops" and out["requests"]:
                    link["conflict"] = True
            finally:
                out["closed"] = base.stamp()
                emit(out)
    finally:
        link.clear()


def main():
    logging.disable(sys.maxsize)
    reports = []

    def emit(report):
        reports.append(report)
        print(json.dumps(report, ensure_ascii=True), flush=True)

    try:
        h.require(sys.argv[1:] == ["--exclusive-history-once"] and sys.flags.isolated
                  and sys.flags.dont_write_bytecode and sys.flags.no_site and not sys.stdin.isatty(),
                  "explicit_release_required")
        import site
        sys.path.append(site.getusersitepackages())
        preflight()
        address = base.public_site()
        sources = sys.stdin.read(4096).splitlines()
        h.require(len(sources) == 2 and all(sources), "source_references")
        serial(address, sources, datetime.now(h.ZONE).date(), emit)
    except BaseException:
        emit({"stage": "halt", "closed": base.stamp(), "blocked": "stopped"})
    return 2 if any("blocked" in r for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
