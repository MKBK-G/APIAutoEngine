"""Explicit, single-session operator test. Run as a module, never through pytest."""
import json
import logging
import os
import sys

from keywords.login_diagnostics import login_code


def record_login_code(row, body):
    """Keep the wire diagnosis before stopping, without logging the original code."""
    diagnosis = login_code(body)
    row.update(diagnosis)
    if diagnosis["codeClass"] != "integer_200":
        raise AssertionError("business_not_ok")


def check_link(key, value):
    # Keep the declared JSON types. Do not coerce returned identifiers.
    assert value not in ("", None)
    if (key.startswith("model_") and not key.startswith("model_code_")) or key == "applied_company":
        assert type(value) is int and 0 < value < 2**63
    if key == "order":
        assert isinstance(value, str) and 0 < len(value) <= 128


def type_only(value):
    return {type(None): "null", str: "string", int: "integer", float: "number",
            bool: "boolean", list: "array", dict: "object"}.get(type(value), "other")


def model_id_evidence(value):
    """Compare transport type and canonical path representation separately, never coerce an input."""
    text = str(value)
    decimal = (type(value) in (str, int) and 0 < len(text) <= 19 and
               text.isascii() and text.isdecimal() and not text.startswith("0"))
    return {"idWire": type_only(value), "positiveInt64Path": decimal and int(text) < 2**63}


def isolated():
    if not __debug__ or not sys.dont_write_bytecode:
        raise RuntimeError("use -B and enable assertions")
    out = os.dup(1)
    with open(os.devnull, "wb") as null:
        os.dup2(null.fileno(), 1)
        os.dup2(null.fileno(), 2)
    logging.disable(sys.maxsize)
    for key in ("SSLKEYLOGFILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "PYTEST_ADDOPTS",
                "NETRC", "PYTEST_PLUGINS", "PYTEST_DEBUG"):
        os.environ.pop(key, None)
    return out


def main(report):
    import datetime as dt
    import re
    import subprocess
    import tempfile
    from pathlib import Path
    from urllib.parse import urlsplit

    import yaml
    from urllib3.util.retry import Retry
    from core.context import TestContext
    from core.yaml_runner import load_case, run_case
    from keywords.library import KeywordLibrary
    from core.cases import HERE, MODULES, verified

    tz = dt.timezone(dt.timedelta(hours=8))

    def now():
        return dt.datetime.now(tz)

    def stamp():
        return now().isoformat(timespec="seconds")

    def workstation(command):
        proc = subprocess.run(["node", "studio/agent.cjs", command, "SMK-01"],
                              cwd=Path("E:/Application/dsh-testbench"), capture_output=True,
                              timeout=15, check=True)
        return json.loads(proc.stdout.decode("utf-8-sig"))

    report["stage"] = "preflight"
    assert Path.cwd().resolve() == HERE.parent
    cases = verified(MODULES[0], "manifest_ops.json")
    report["validated"] = len(cases)
    current, plan = workstation("get"), workstation("plan")
    env = yaml.safe_load(Path("config/config.yaml").read_text(encoding="utf8"))["environments"]["vland"]
    base = env["base_url"].rstrip("/")
    api = base + "/admin-api"
    origin = urlsplit(api)
    assert origin.scheme == "https" and not (origin.username or origin.password or origin.query or origin.fragment)
    assert current["environment"] == "测试环境" and plan["execution"]["site"]
    assert plan["id"] == current["case"]["id"] == "SMK-01"
    assert plan["rev"] == current["rev"] and plan["execution"]["apiRoot"].rstrip("/") == api
    assert current["apiBase"].rstrip("/") == api
    assert set(env["headers"]) == {"Accept", "Content-Type"}
    report["revision"] = current["rev"]
    ref = load_case("tests/testcases/login.yaml")["case"]["steps"][0]["send_post"]
    ctx = TestContext(env)
    ctx.variables.update(base_url=base, month=now().strftime("%Y-%m"),
                         yesterday=(now().date() - dt.timedelta(days=1)).isoformat())
    assert ctx.resolve(cases["API-A-O"]["case"]["steps"][0]["send_post"]) == ctx.resolve(ref)
    assert all(ctx.get_var(k) for k in ("admin_username", "admin_password"))
    report.update(month=ctx.get_var("month"), yesterday=ctx.get_var("yesterday"))
    spec = json.loads(next(Path(".").glob("*.swagger.json")).read_text(encoding="utf-8-sig"))
    for name, doc in cases.items():
        verb, request = next(iter(doc["case"]["steps"][0].items()))
        path = request["url"].split("/admin-api", 1)[1]
        path = re.sub(r"\$\{\w+\}", "{id}", path)
        method = verb[5:]
        if name == "API-A-O":
            assert path == "/login" and method == "post"
            continue
        definition = spec["paths"][path][method]
        assert path == "/account/status" or path.startswith("/ops/")
        assert not re.search(r"审核通过|提交|新增|开通|修改|生成|写入|启用|冻结|触发|手动同步|重发|删除|变更|编辑", definition["summary"])
        if "key" in path.lower():
            assert path == "/ops/vendor-key/company/statistics" and method == "get"
        if method == "post":
            assert path in {
                "/ops/companyEntryApply/page", "/ops/government/page", "/ops/model/page",
                "/ops/model-call-record/page", "/ops/cost-reconciliation/statistics",
                "/ops/cost-reconciliation/model-gross-profit-details", "/ops/vendor-reconciliation/overview",
                "/ops/vendor-reconciliation/sync-records",
            }
    if sys.argv[1:] in (["--exclusive-model-links"], ["--check-model-links"]):
        ids = ["API-A-O"]
        for code in ("TX", "ALI", "VOL", "DX"):
            ids += ["API-00-O-" + code, "API-00-O-" + code + "-DETAIL"]
        cases = {key: cases[key] for key in ids}
        report["selected"] = len(cases)
    if sys.argv[1:] in (["--check"], ["--check-model-links"]):
        report["stage"] = "offline"
        return
    if sys.argv[1:] not in (["--exclusive-ops-once"], ["--exclusive-model-links"]):
        raise RuntimeError("no release")
    report["stage"] = "live"
    kw = KeywordLibrary(ctx)
    session = kw.client.session
    assert not session.cookies and not session.auth and not session.proxies
    session.trust_env = False
    session.get_adapter(api).max_retries = Retry(total=0, read=0, status=0, connect=0, redirect=0, other=0)
    raw = session.send
    done = set()
    ready = set()
    report["rows"] = []
    report["started"] = stamp()

    def send(prepared, **opts):
        assert not row["requests"] and name not in done
        assert prepared.url.split("?")[0] == expected["url"] and prepared.url.startswith(api + "/")
        assert prepared.method == verb[5:].upper() and opts.get("verify") is True and not opts.get("proxies")
        assert not prepared.headers.get("Proxy-Authorization")
        if name == "API-A-O":
            assert not session.cookies and not prepared.headers.get("Authorization")
        else:
            assert prepared.headers.get("Authorization") == "Bearer " + ctx.get_var("session_token")
        if prepared.method == "POST":
            assert json.loads(prepared.body) == expected["json"]
        opts["allow_redirects"] = False
        row["requests"] = 1
        report["requests"] += 1
        res = raw(prepared, **opts)
        row["http"] = res.status_code
        if res.status_code == 200:
            body = res.json()
            if meta["响应"] == "login":
                try:
                    record_login_code(row, body)
                except AssertionError:
                    res.close()
                    raise
            else:
                code = body.get("code") if isinstance(body, dict) else None
                row["code"] = code if type(code) is int and -99999 <= code <= 99999 else "other"
            if isinstance(body, dict):
                data = body.get("data")
                row["shape"] = type(data).__name__
                if meta["响应"] == "login":
                    row["messageMatch"] = body.get("msg") == "操作成功"
                if isinstance(data, list):
                    row["n"] = len(data)
                if type(body.get("total")) is int:
                    row["emptyTotal"] = body["total"] == 0
        return res

    session.send = send

    def check_body():
        data = ctx.get_var("observed")
        kind = meta["响应"]
        filters = expected.get("json", expected.get("params", {}))
        if kind == "login":
            token = ctx.get_var("session_token")
            row["extracted"] = isinstance(token, str) and bool(token.strip())
            assert row["extracted"]
            return
        if kind == "object":
            assert isinstance(data, dict)
            records = [data]
        else:
            assert isinstance(data, list)
            records = data
        for obj in records:
            assert isinstance(obj, dict)
            assert all(k in obj and obj[k] not in (None, "") for k in meta["必核字段"])
        if kind == "page":
            total = ctx.last_response.json()["total"]
            assert type(total) is int and total >= 0
            assert len(data) == min(total, filters["pageSize"]) and filters["pageNum"] == 1
            row["paging"] = True
            for f in ("cloudVendor", "status", "auditStatus", "callStatus"):
                if f in filters:
                    assert all(r.get(f) == filters[f] for r in records)
            row["filter"] = bool(data)
            if not data:
                row["sample"] = "empty"
            if name.startswith(("API-04-O-", "API-04I-O")):
                assert all(x["callStatus"] in ("SUCCESS", "FAILED") for x in data)
                row["uniqueFirstPage"] = len({r["callId"] for r in data}) == len(data)
                row["chargeFields"] = bool(data) and all(
                    all(r.get(k) is not None for k in ("charge", "chargedAmount", "pointsConsumption")) for r in data)
                row["snapshotSeen"] = any(bool(r.get("billingPriceSnapshot")) for r in data)
                assert row["uniqueFirstPage"]
        if kind == "history":
            rows = [r for r in records if r["rechargeRecordId"] == ctx.get_var("order")
                    and r["submissionSequence"] == ctx.get_var("order_sequence")]
            assert len(rows) == 1 and rows[0]["companyId"] == ctx.get_var("order_company")
            assert rows[0]["status"] == "CONFIRMED" and rows[0]["rechargeAmount"] == ctx.get_var("amount")
            assert rows[0]["convertedPoints"] == ctx.get_var("points")
            row["sameOrder"] = True
        if name.startswith("API-KEY-O-"):
            assert all(type(data[k]) is int and data[k] >= 0 for k in
                       ("normal", "invalid", "disabled", "companyKey", "publicKey", "total"))
            if data.get("platform") is not None:
                assert data["platform"] == 1
            row["aggregateOnly"] = True
            row["disabledSeen"] = data["disabled"] > 0
        if name.startswith("API-00-O-") and name.endswith("-DETAIL"):
            row["effectiveDatePresent"] = bool(data.get("effectiveDate"))
            row["pricingPresent"] = any(data.get(k) is not None for k in
                                        ("systemPrice", "billingConfig", "billingPriceRanges", "pointsUnitPrice"))
        if name == "API-04S-O":
            assert type(data["billCostAvailable"]) is bool
            row["costAvailable"] = data["billCostAvailable"]
        if name.startswith("API-RV-O-") and kind == "object":
            assert type(data["connected"]) is bool
            row["connected"] = data["connected"]
            row["settled"] = data.get("settled") is True

    try:
        with tempfile.TemporaryDirectory(prefix="token-ro-") as tmp:
            tempfile.tempdir = tmp
            for name, doc in cases.items():
                meta, body = doc["contract"], doc["case"]
                row = {"id": name, "time": stamp(), "requests": 0}
                report["rows"].append(row)
                if not set(meta["前序"]).issubset(ready):
                    row["result"] = "blocked-precondition"
                    continue
                ctx.last_response = None
                ctx.variables.pop("observed", None)
                verb, request = next(iter(body["steps"][0].items()))
                expected = ctx.resolve(request)
                tail = meta["末尾提取数"] if meta["响应"] == "page" else 0
                steps = body["steps"]
                try:
                    row["stage"] = "keyword"
                    for number, step in enumerate(steps[:-tail] if tail else steps, start=1):
                        row["step"] = number
                        run_case(kw, {"steps": [step]})
                    if meta["响应"] == "login":
                        assert row["codeClass"] == "integer_200"
                    else:
                        assert row["code"] == 200
                    row["stage"] = "business"
                    check_body()
                    if tail and not ctx.get_var("observed"):
                        row["result"] = "page-empty"
                    else:
                        if tail:
                            row["stage"] = "extract"
                            if name == "API-01-O" and ctx.get_var("observed")[0].get("companyId") is None:
                                row["result"] = "missing-link"
                                continue
                            for number, item in enumerate(steps[-tail:], start=len(steps)-tail+1):
                                row["step"] = number
                                run_case(kw, {"steps": [item]})
                                key = item["extract"]["name"]
                                value = ctx.get_var(key)
                                row["linkType"] = type_only(value)
                                if key.startswith("model_") and not key.startswith("model_code_"):
                                    row.update(model_id_evidence(value))
                                check_link(key, value)
                                row.pop("linkType")
                        row["result"] = "pass" if row.get("sample") != "empty" else "page-empty"
                        ready.add(name)
                    row.pop("stage", None)
                    row.pop("step", None)
                except Exception as error:
                    row["result"] = "failed" if row.get("http") else "blocked"
                    row["reason"] = type(error).__name__ if isinstance(
                        error, (AssertionError, ValueError, KeyError, TypeError, OSError)) else "exception"
                finally:
                    done.add(name)
                    if ctx.last_response is not None:
                        ctx.last_response.close()
                if name.startswith("API-A-") and row["result"] != "pass":
                    break
                if row.get("http") in (401, 403, 429) or row.get("code") in (401, 403, 429) or not row.get("http"):
                    break
    finally:
        ctx.variables.clear()
        ctx.last_response = None
        session.cookies.clear()
        session.close()
        report["closed"] = stamp()
        report["tempClean"] = not os.path.exists(tmp)
        report["stage"] = "closed"


if __name__ == "__main__":
    output = isolated()
    result = {"requests": 0}
    try:
        main(result)
    except Exception as error:
        result["fatal"] = type(error).__name__
    os.write(output, (json.dumps(result, ensure_ascii=True) + "\n").encode("ascii"))
    os.close(output)
    sys.exit(int("fatal" in result or any(
        row.get("result") not in ("pass", "page-empty") for row in result.get("rows", []))))
