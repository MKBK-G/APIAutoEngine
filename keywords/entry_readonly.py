"""In-memory inspection of API-01-O and API-01-O-LINK, without raw response logging."""
from collections import Counter
import json
import re


PAGE = "/ops/companyEntryApply/page"
DETAIL = "/ops/company/"
APPROVED = "APPROVED"
MAX_INT64 = (1 << 63) - 1
MISSING = object()
KINDS = ("missing", "null", "empty", "blank", "integer", "decimal_text",
         "invalid_integer", "other_text", "boolean", "number", "other")


class EntryStop(Exception):
    """Fixed internal reason only."""


def require(condition, reason):
    if not condition:
        raise EntryStop(reason)


def project_response(raw, *, page):
    """Drop contacts, certificates, opaque attributes and messages during decoding."""
    keep = {"code", "data", "id", "auditStatus", "companyName"}
    keep.update({"companyId", "total"} if page else {"status"})

    def selected(pairs):
        result = {}
        for name, value in pairs:
            if name in keep:
                require(name not in result, "ambiguous_json")
                result[name] = value
        return result

    try:
        result = json.loads(raw, object_pairs_hook=selected)
    except (ValueError, TypeError, RecursionError):
        result = None
    require(type(result) is dict, "invalid_json")
    return result


def id_kind(value):
    if value is MISSING:
        return "missing"
    if value is None:
        return "null"
    if type(value) is int:
        return "integer" if 0 < value <= MAX_INT64 else "invalid_integer"
    if type(value) is str:
        if not value:
            return "empty"
        if not value.strip():
            return "blank"
        if re.fullmatch(r"[1-9][0-9]{0,18}", value) and (len(value) < 19 or value <= str(MAX_INT64)):
            return "decimal_text"
        return "other_text"
    return {bool: "boolean", float: "number"}.get(type(value), "other")


def _decimal(value):
    # Only a canonical digit string or an exact integer can supply a path segment.
    kind = id_kind(value)
    if kind == "integer":
        return str(value)
    return value if kind == "decimal_text" else None


class EntryKeywords:
    """One page followed by at most one linked detail in the same authorized transport."""
    def __init__(self, exchange, report):
        self._exchange = exchange
        self._report = report
        self._started = False
        self._sample = None

    def _read(self, label, method, path, payload=None):
        http, obj = self._exchange(method, path, payload)
        code = obj.get("code") if type(obj) is dict else None
        self._report[label + "Http"] = http
        self._report[label + "Code200"] = type(code) is int and code == 200
        require(http == 200 and self._report[label + "Code200"], label + "_response")
        return obj

    def approved_page(self, params):
        require(not self._started, "no_repeat")
        self._started = True
        require(params == {"pageNum": 1, "pageSize": 10, "auditStatus": APPROVED}
                and type(params["pageNum"]) is int and type(params["pageSize"]) is int, "filter")
        result = self._read("page", "POST", PAGE, params)
        rows, total = result.get("data"), result.get("total")
        out = self._report
        out["array"] = type(rows) is list
        out["totalInteger"] = type(total) is int and 0 <= total <= MAX_INT64
        out["paging"] = out["array"] and out["totalInteger"] and len(rows) == min(total, params["pageSize"])
        require(out["paging"], "paging")
        out["count"] = len(rows)
        require(all(type(row) is dict for row in rows), "invalid_row")
        kinds = [id_kind(row.get("companyId", MISSING)) for row in rows]
        out["companyIdKinds"] = dict(Counter(kinds))
        out["approvedCount"] = sum(row.get("auditStatus") == APPROVED for row in rows)
        out["allApproved"] = out["approvedCount"] == len(rows)
        require(rows, "empty_page")
        out["firstCompanyKind"] = kinds[0]
        out["firstStrict"] = kinds[0] == "integer"
        out["allCompanyIdsStrict"] = all(k == "integer" for k in kinds)
        out["allApplicationIdsStrict"] = all(id_kind(row.get("id")) == "integer" for row in rows)
        require(out["allApproved"], "approval_filter")
        # Uniqueness is local to this authorized page. Never substitute the application ID.
        companies = [_decimal(row.get("companyId")) for row in rows]
        applications = [_decimal(row.get("id")) for row in rows]
        company_counts, application_counts = Counter(companies), Counter(applications)
        for index, row in enumerate(rows):
            segment, application = companies[index], applications[index]
            if segment is None or company_counts[segment] != 1:
                continue
            if application is None or application_counts[application] != 1:
                continue
            name = row.get("companyName")
            if type(name) is not str or not name.strip():
                continue
            self._sample = segment, name
            out.update(selectedFirst=index == 0, selectedKind=kinds[index], uniqueOnPage=True)
            return
        raise EntryStop("no_unique_sample")

    def linked_company(self):
        require(self._sample is not None, "no_sample")
        segment, name = self._sample
        self._sample = None
        obj = self._read("link", "GET", DETAIL + segment).get("data")
        require(type(obj) is dict, "invalid_detail")
        kind = id_kind(obj.get("id", MISSING))
        checks = {
            "sameCompany": _decimal(obj.get("id")) == segment,
            "sameName": obj.get("companyName") == name,
            "approved": obj.get("auditStatus") == APPROVED,
            "statusValid": obj.get("status") in ("NORMAL", "DISABLED", "FROZEN"),
        }
        self._report.update(linkKind=kind, linkStrict=kind == "integer", matches=checks)
        require(all(checks.values()), "link_mismatch")
