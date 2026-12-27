"""Pure history joins. Only summaries are printable. All anchors are single-run and volatile."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import re

if __package__:
    from core.scope_supplement import Blocked, identifier, require
else:
    from scope_supplement import Blocked, identifier, require

ZONE = timezone(timedelta(hours=8))
PAGE = {"pageNum": 1, "pageSize": 1}
BASE = ("inputTokens", "outputTokens", "cacheHitTokens", "tokenUsage")
EXTRA = ("explicitCacheHitTokens", "explicitCacheWriteTokens",
         "explicitCacheWrite5mTokens", "explicitCacheWrite1hTokens")
METHODS = ("normal", "unfreeze_return", "floor_charge")


def same(a, b):
    return type(a) is type(b) and a == b and a is not None


def valid_id(value):
    identifier(value, Counter())
    return type(value) is int


def text(value):
    return type(value) is str and value == value.strip() and bool(value) and value.isprintable()


def exact(row, field, expected):
    require(same(row.get(field), expected), "mismatch_" + field)


def page(body, result, unique=True):
    n, data = body.get("total"), body.get("data")
    require(type(n) is int and n >= 0 and type(data) is list, "page_shape")
    require(len(data) == min(1, n), "page_count")
    result.update(returned=len(data), scope_total="zero" if not n else "one" if n == 1 else "many")
    require(n > 0, "empty_page")
    require(not unique or n == 1, "not_unique")
    require(type(data[0]) is dict, "row_shape")
    return data[0]


def calendar(today):
    return today - timedelta(days=7), today - timedelta(days=1)


def history_query(today):
    start, end = calendar(today)
    return dict(PAGE, capability="TEXT", callStatus="SUCCESS",
                beginTime=str(start) + " 00:00:00", endTime=str(end) + " 23:59:59")


def local_time(value):
    require(text(value) and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})?",
        value), "time_format")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise Blocked("invalid_time") from None
    return dt.astimezone(ZONE) if dt.tzinfo else dt.replace(tzinfo=ZONE)


def numeric(row, field):
    if field not in row:
        return "missing"
    n = row[field]
    if n is None:
        return "null"
    if field in BASE + EXTRA:
        valid = type(n) is int and 0 <= n < 2**63
    else:
        valid = (type(n) is int or (type(n) is Decimal and n.is_finite())) and n >= 0
    return ("zero" if n == 0 else "positive") if valid else "invalid"


def usable(row, key):
    return numeric(row, key) in ("zero", "positive")


def metrics(row):
    result = {k: numeric(row, k) for k in BASE + EXTRA + ("pointsConsumption",)}
    # Cached input is included in inputTokens. Do not add it to total again.
    result["input_plus_output"] = (row["inputTokens"] + row["outputTokens"] == row["tokenUsage"]
        if all(usable(row, k) for k in ("inputTokens", "outputTokens", "tokenUsage")) else None)
    result["cache_subset"] = (row["cacheHitTokens"] <= row["inputTokens"]
        if all(usable(row, k) for k in ("cacheHitTokens", "inputTokens")) else None)
    return result


def settled(row):
    value = row.get("settlementMethod")
    require(type(value) is int and value in (0, 1, 2), "settlement_missing_or_invalid")
    return METHODS[value]


def enterprise_sample(body, today, out):
    row = page(body, out, unique=False)
    exact(row, "capability", "TEXT")
    exact(row, "callStatus", "SUCCESS")
    require(row.get("modelType") in ("NORMAL", "API"), "channel")
    require(all(text(row.get(k)) for k in ("callId", "modelName", "modelCode")), "text_anchor")
    start, end = calendar(today)
    stamp = local_time(row.get("callTime"))
    require(start <= stamp.date() <= end, "outside_period")
    out.update(call_id="string_unique_in_sample", business_day=str(stamp.date()),
               channel=row["modelType"], metrics=metrics(row), settlement=settled(row))
    return row


def cost_query(row, company):
    valid_id(company)
    stamp = local_time(row["callTime"]).replace(microsecond=0)
    until = min(stamp + timedelta(seconds=1), stamp.replace(hour=23, minute=59, second=59))
    return dict(PAGE, companyId=company, capability="TEXT", modelType=row["modelType"],
                beginTime=stamp.strftime("%Y-%m-%d %H:%M:%S"), endTime=until.strftime("%Y-%m-%d %H:%M:%S"))


def compare_number(a, b, key):
    if not usable(a, key) or not usable(b, key):
        return "unavailable"
    return "equal" if a[key] == b[key] else "different"


def compare_row(row, sample, out):
    for key in ("callId", "modelType", "modelName"):
        exact(row, key, sample[key])
    require(local_time(row.get("callTime")) == local_time(sample["callTime"]), "different_time")
    out.update(time_raw_equal=same(row["callTime"], sample["callTime"]),
               points=compare_number(row, sample, "pointsConsumption"),
               settlement=settled(row), method_equal=settled(row) == settled(sample))


def consumption(body, sample, company, out):
    row = page(body, out)
    if "companyId" in row:
        exact(row, "companyId", company)
    for key in ("modelCode", "capability"):
        exact(row, key, sample[key])
    compare_row(row, sample, out)
    out["linked"] = True


def ops_query(sample, company):
    valid_id(company)
    require(text(sample["callId"]), "call_id")
    # JSON int64 request only. Never rewrite a response identifier for comparison.
    return dict(PAGE, callId=sample["callId"], companyId=int(company))


def operations(body, sample, company, name, out):
    row = page(body, out)
    exact(row, "companyId", company)
    exact(row, "callStatus", "SUCCESS")
    if name is not None:
        exact(row, "companyName", name)
    require(text(row.get("companyName")), "missing_company_name")
    compare_row(row, sample, out)
    out["metrics"] = metrics(row)
    out["compared"] = {k: compare_number(sample, row, k) for k in BASE + EXTRA}
    out["government_integer"] = valid_id(row.get("governmentId"))
    out["linked"] = True
    return row


def primary(data, account, out):
    exact(data, "loginPhone", account)
    exact(data, "status", "NORMAL")
    exact(data, "primaryAccount", True)
    require(text(data.get("governmentName")), "agency_name")
    out["agency_integer"] = valid_id(data.get("governmentId"))
    require(data.get("permissionScope") in ("FULL_VIEW", "SUPERVISOR"), "no_directory_scope")
    return data["governmentId"]


def directory(body, agency, company, name, out):
    row = page(body, out)
    exact(row, "governmentId", agency)
    exact(row, "companyId", company)
    exact(row, "companyName", name)
    out.update(linked=True, company_integer=valid_id(company), agency_integer=valid_id(agency))


def scope_queries(sample, name, today):
    require(text(name), "company_name")
    day = local_time(sample["callTime"]).date()
    start, end = calendar(today)
    require(start <= day <= end and sample["modelType"] in ("API", "NORMAL"), "statistics_period")
    month = day.strftime("%Y-%m")
    channel = sample["modelType"]
    period = "CURRENT_MONTH" if month == today.strftime("%Y-%m") else "LAST_MONTH"
    core = dict(range=period, usageScope="APP" if channel == "NORMAL" else "API", modelType=channel)
    company = dict(PAGE, companyName=name, startMonth=month, endMonth=month, modelType=channel)
    return core, company, dict(company, modelName=sample["modelName"])


def unit(row):
    return {"Token": "token", "TOKEN": "token", "Tokens": "token", "万Token": "10k_token",
            "万TOKEN": "10k_token"}.get(row.get("usageUnit"), "unknown")


def usage(row, sample):
    result = dict(unit=unit(row), usage=numeric(row, "usage"), points=numeric(row, "pointsConsumption"))
    # A lower-bound diagnostic only, never a single-call/month reconciliation.
    if result["unit"] == "token" and usable(row, "usage") and usable(sample, "tokenUsage"):
        result["at_least_sample"] = row["usage"] >= sample["tokenUsage"]
    return result


def full_name(profile, company):
    """Top-level and nested projections must agree. Null names provide no anchor."""
    found = set()
    for obj in (profile, profile.get("data"), profile.get("user"),
                profile.get("data", {}).get("user") if type(profile.get("data")) is dict else None):
        if type(obj) is not dict:
            continue
        if obj.get("companyId") is not None:
            exact(obj, "companyId", company)
        name = obj.get("companyName")
        if name is not None and name != "":
            require(text(name), "name_format")
            found.add(name)
    require(len(found) <= 1, "name_conflict")
    return next(iter(found), None)


def enterprise(get, account, today, link, out):
    current = get("current")["data"]
    exact(current, "role", "ENTERPRISE_ADMIN")
    exact(current, "phone", account)
    exact(current, "status", "NORMAL")
    company = current.get("companyId")
    out["company_integer"] = valid_id(company)
    out["department_integer"] = valid_id(current.get("deptId"))
    link["company"] = company
    name = full_name(current, company)
    if name is None:
        name = full_name(get("profile"), company)
        out["name_source"] = "profile" if name else "absent"
    else:
        out["name_source"] = "current"
    if name is None:
        response = get("confirmed", dict(PAGE, companyId=company, status="CONFIRMED"))
        if response.get("total") == 0 and response.get("data") == []:
            out["name_source"] = "empty_confirmed"
        else:
            row = page(response, {}, unique=False)
            exact(row, "companyId", company)
            name = full_name(row, company)
            out["name_source"] = "confirmed" if name else "absent"
    if name is not None:
        link["name"] = name
    out["sample"] = {}
    row = enterprise_sample(get("calls", history_query(today)), today, out["sample"])
    if row.get("companyId") is not None:
        exact(row, "companyId", company)
    if row.get("companyName") is not None and name is not None:
        exact(row, "companyName", name)
    link["sample"] = row
    out["consumption"] = {}
    consumption(get("cost", cost_query(row, company)), row, company, out["consumption"])


def operator(get, link, out):
    sample, company = link["sample"], link["company"]
    row = operations(get("ops_calls", ops_query(sample, company)), sample, company, link.get("name"), out)
    link["agency"] = row["governmentId"]
    link["name"] = row["companyName"]
    link["ops_model"] = row.get("modelId")
    link["vendor"] = row.get("cloudVendor")


def government(get, account, today, link, out):
    agency = primary(get("primary")["data"], account, out)
    if "agency" in link:
        require(same(link["agency"], agency), "agency_conflict_before_search")
        out["ops_agency_match"] = True
    if "company" not in link or not text(link.get("name")) or link.get("conflict"):
        raise Blocked("no_verified_company")
    company, name = link["company"], link["name"]
    out["directory"] = {}
    directory(get("directory", dict(PAGE, keyword=name)), agency, company, name, out["directory"])
    require("sample" in link, "no_call_for_statistics")
    sample = link["sample"]
    core, query, detail = scope_queries(sample, name, today)
    out["period"] = query["startMonth"]
    out["scope"] = core["usageScope"]
    metrics_row = get("core", core)["data"]
    out["core"] = {k: numeric(metrics_row, k) for k in ("tokenUsage", "totalTokenUsage", "aiTextTokenUsage")}
    out["by_company"] = {}
    company_row = page(get("by_company", query), out["by_company"])
    exact(company_row, "companyId", company)
    exact(company_row, "companyName", name)
    out["by_company"].update(usage(company_row, sample))
    out["by_model"] = {}
    model = page(get("by_model", detail), out["by_model"])
    exact(model, "modelName", sample["modelName"])
    exact(model, "capability", "TEXT")
    exact(model, "callCompanyCount", 1)
    if link.get("ops_model") is not None:
        valid_id(link["ops_model"])
        exact(model, "modelId", link["ops_model"])
    if link.get("vendor") is not None:
        exact(model, "cloudVendor", link["vendor"])
    out["by_model"].update(usage(model, sample), ops_model_verified=link.get("ops_model") is not None)
