"""Six opt-in model scenarios. No transport, disk cache, login or process global state."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
import re

from core.context import TestContext
from keywords.assertions import AssertKeywords
from keywords.variables import VariableKeywords
from keywords.model_wire import list_filter
from core import scope_supplement as scope

TX = scope.VENDORS["TX"]
OPS = "API-00-O-TX"
PLAZA = "API-00-E"
CURRENT = "API-A-E"
PERSONAL = "API-KEY-E-MODEL"
COMPANY = "API-03M-E-TX"
CROSS = "API-R-00-CROSS"
VISIBLE = "API-R-KEY-TX-VISIBLE"
SOURCES = {CROSS: (OPS, COMPANY, PLAZA), VISIBLE: (COMPANY, PLAZA, PERSONAL)}
for code in scope.VENDORS:
    company_source = "API-03M-E-" + code
    SOURCES["API-R-03M-" + code] = (CURRENT, PLAZA, company_source, company_source + "-DEPT")
VENDOR = {"API-03M-E-" + code + suffix: vendor for code, vendor in scope.VENDORS.items()
          for suffix in ("", "-DEPT")}


def request_for(source, page=1):
    if source == OPS:
        return dict(list_filter(TX), pageNum=page)
    if source in VENDOR:
        return {"cloudVendor": VENDOR[source]}
    if source == PLAZA:
        return {"modelType": "NORMAL"}
    if source in (CURRENT, PERSONAL):
        return None
    raise ValueError("unsupported source")


@dataclass(frozen=True, repr=False)
class Reply:
    """Tagged at capture time. The opaque run marker must never be serialized."""
    run: object
    source: str
    params: dict | None
    company: object
    status_code: int
    body: dict

    def json(self):
        return self.body


class Failed(AssertionError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def check(ok, reason):
    if not ok:
        raise Failed(reason)


def need(ok, reason):
    if not ok:
        raise scope.Blocked(reason)


def strict_request(actual, expected):
    return actual is expected is None or (
        type(actual) is dict and type(expected) is dict and actual.keys() == expected.keys()
        and all(type(actual[k]) is type(v) and actual[k] == v for k, v in expected.items()))


def validate_source(item, source, run, company, page):
    need(type(item) is Reply and item.run is run and type(run) is object
         and item.source == source, "foreign_response")
    need(strict_request(item.params, request_for(source, page)), "request_scope")
    if source == OPS:
        need(item.company is None, "wrong_role")
    else:
        need(type(item.company) is type(company) and item.company == company, "different_company")
    check(type(item.status_code) is int and item.status_code == 200, "http")
    body = item.json()
    check(type(body) is dict and type(body.get("code")) is int and body["code"] == 200, "code")
    need(body.get("data") is not None, "missing_data")
    return body


def date_info(row):
    if "effectiveDate" not in row:
        return "missing"
    s = row["effectiveDate"]
    if s is None:
        return "null"
    if type(s) is not str or not s.strip():
        return "invalid"
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s):
            date.fromisoformat(s)
            return "date"
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})?", s):
            return "offset" if datetime.fromisoformat(s).tzinfo else "naive"
    except ValueError:
        pass
    return "invalid"


def compare_dates(a, b):
    left, right = date_info(a), date_info(b)
    if {left, right} & {"missing", "null", "invalid"}:
        return left + "/" + right
    x, y = a["effectiveDate"], b["effectiveDate"]
    if x == y:
        return "raw_equal"
    if left != right:
        return "precision_or_timezone_unknown"
    if left == "date":
        return "day_conflict"
    if datetime.fromisoformat(x) == datetime.fromisoformat(y):
        return "equivalent"
    return "instant_conflict" if left == "offset" else "wall_time_difference"


def validate_page(item, run, number, total, seen):
    """Same guard before advancing a live page and on offline evaluation."""
    body = validate_source(item, OPS, run, None, number)
    rows, n = body["data"], body.get("total")
    check(type(n) is int and 0 <= n < 2**63, "total_type")
    check(total is None or total == n, "total_drift")
    offset = 10 * (number - 1)
    check(type(rows) is list and (number == 1 or offset < n)
          and len(rows) == min(10, n - offset), "page_size")
    for row in rows:
        check(type(row) is dict and row.get("cloudVendor") == TX and
              row.get("status") == "LISTED", "page_filter")
        identity = scope.identifier(row.get("id"), Counter())
        # Render only to reject aliases, never to match across sources.
        segment = str(identity[1])
        check(segment not in seen, "duplicate_page_id")
        seen.add(segment)
    return n


def metadata(a, b):
    for name in ("modelCode", "capability"):
        check(type(a.get(name)) is str and a[name].strip() and a[name] == b.get(name),
              "metadata_" + name)
    check(a["capability"] in ("TEXT", "IMAGE", "AUDIO", "VIDEO"), "capability")


def vendor_guard(rows, vendor, channel="NORMAL"):
    for row in rows:
        check(row.get("cloudVendor", vendor) == vendor, "vendor_conflict")
        check(row.get("modelType", channel) == channel, "channel_conflict")


class ModelAssertions(AssertKeywords, VariableKeywords):
    def __init__(self, name, responses, report):
        self.ctx = TestContext({})
        self.report = report
        self.responses = responses
        self.sources = SOURCES[name]
        # Enterprise scope is the tenant anchor for every scenario.
        source = next(s for s in self.sources if s in VENDOR)
        self.vendor = VENDOR[source]
        anchor = responses[source]
        need(type(anchor) is Reply, "untagged")
        self.run = anchor.run
        self.company = anchor.company
        scope.identifier(self.company, Counter())
        report.update(id_types={}, strict_int64=True, version="not_declared")

    def bind(self, source):
        item = self.responses[source]
        if source == OPS:
            need(type(item) in (tuple, list) and item, "missing_inventory")
            item = item[0]
        validate_source(item, source, self.run, self.company, 1)
        self.ctx.last_response = item

    def indexed(self, name, rows, field):
        index, counts = scope.index(rows, field)
        self.report["id_types"][name] = dict(counts)
        self.report["strict_int64"] &= not counts["string"]
        return index

    def listed_inventory(self, vendor, channel, page_size):
        check((vendor, channel, page_size) == (TX, "NORMAL", 10), "inventory_plan")
        total, seen, rows = None, set(), []
        for number, item in enumerate(self.responses[OPS], 1):
            total = validate_page(item, self.run, number, total, seen)
            rows.extend(item.json()["data"])
        need(total and len(rows) == total, "incomplete_inventory")
        self.inventory = self.indexed("inventory", rows, "id")
        self.normal = {k: r for k, r in self.inventory.items() if r.get("modelType") == channel}
        api = sum(r.get("modelType") == "API" for r in rows)
        self.report.update(total=total, normal=len(self.normal), api=api,
                           unknown=total-len(self.normal)-api)
        check(not self.report["unknown"], "unknown_channel")
        need(self.normal, "no_normal_models")

    def company_models(self, vendor):
        item = self.ctx.last_response
        check(VENDOR[item.source] == vendor == self.vendor, "vendor_plan")
        self.company_rows = item.json()["data"]
        self.models = self.indexed("enterprise", self.company_rows, "modelId")
        vendor_guard(self.company_rows, vendor)
        # Additional same-run vendor views can disprove an attribution, never
        # supply missing rows. A typed alias cannot legitimize a collision.
        claimed = {str(k[1]) for k in self.models}
        for source, other_vendor in VENDOR.items():
            if other_vendor == vendor or source.endswith("-DEPT") or source not in self.responses:
                continue
            other = validate_source(self.responses[source], source, self.run, self.company, 1)
            for row in other["data"]:
                if type(row) is dict and type(row.get("modelId")) in (str, int):
                    check(str(row["modelId"]) not in claimed, "vendor_claim_conflict")
        self.report["enabled"] = scope.flags(self.company_rows, "enterpriseEnabled")

    def normal_catalog(self, channel):
        check(channel == "NORMAL", "catalog_plan")
        groups = self.ctx.last_response.json()["data"]
        need(type(groups) is list and groups, "no_catalog")
        rows = []
        for g in groups:
            check(type(g) is dict and type(g.get("models")) is list and
                  type(g.get("modelCount")) is int and g["modelCount"] == len(g["models"]),
                  "catalog_count")
            for r in g["models"]:
                check(type(r) is dict and r.get("modelType") == channel and
                      r.get("capability") == g.get("capability"), "catalog_scope")
                rows.append(r)
        self.catalog = self.indexed("catalog", rows, "id")

    def assert_cross(self, enterprise_enabled, authorized):
        # The plaza is not vendor-filtered. Only explicit TX rows or exact TX
        # anchors belong to this comparison. Do not infer from a model name.
        anchors = self.inventory.keys() | self.models.keys()
        plaza = {k: r for k, r in self.catalog.items()
                 if k in anchors or r.get("cloudVendor") == TX}
        vendor_guard(plaza.values(), TX)
        a, b, c = self.normal.keys(), self.models.keys(), plaza.keys()
        first = next(iter(self.inventory))
        self.report.update(first_channel=self.inventory[first]["modelType"],
                           first_in_enterprise=first in b, first_in_catalog=first in c,
                           unassigned=len(self.catalog)-len(c),
                           differences=[len(a-b), len(b-a), len(a-c), len(c-a), len(b-c), len(c-b)])
        check(a == b == c, "different_normal_sets")
        dates = Counter()
        for k, listed in self.normal.items():
            company, visible = self.models[k], plaza[k]
            metadata(listed, company)
            metadata(listed, visible)
            check(visible.get("status") == "LISTED", "status")
            check(company["enterpriseEnabled"] is enterprise_enabled, "enterprise_not_enabled")
            check(visible.get("controlScope") == "DEPT" and
                  visible.get("authorized") is authorized, "department_not_authorized")
            dates[compare_dates(listed, visible)] += 1
        self.report.update(matched=len(a), dates=dict(dates), date_formats={
            key: dict(Counter(map(date_info, rows))) for key, rows in (
                ("ops", self.normal.values()), ("enterprise", self.models.values()),
                ("plaza", plaza.values()))})
        self.report["plaza_date_time_deviations"] = sum(
            date_info(r) in ("date", "naive", "invalid") or
            (date_info(r) == "offset" and r["effectiveDate"][10] != "T")
            for r in plaza.values())
        self.report["authorized_true"] = len(a)
        check(not dates["day_conflict"] and not dates["instant_conflict"], "date_conflict")

    def bind_department(self, role):
        current = self.ctx.last_response.json()["data"]
        need(current.get("role") == role and current.get("status") == "NORMAL", "current_role")
        company = scope.identifier(current.get("companyId"), Counter())
        need(company == scope.identifier(self.company, Counter()), "tenant_mismatch")
        self.dept = scope.identifier(current.get("deptId"), Counter())
        self.report["strict_int64"] &= company[0] is int and self.dept[0] is int

    def _catalog_anchors(self):
        for key, row in self.models.items():
            need(key in self.catalog, "missing_normal_anchor")
            item = self.catalog[key]
            vendor_guard([item], self.vendor)
            metadata(row, item)
            check(item.get("status") == "LISTED", "not_listed")
            yield item

    def require_department_grant(self, control_scope):
        # The full vendor cohort, not the subset already checked in either view.
        for item in self._catalog_anchors():
            need(item.get("controlScope") == control_scope and item.get("authorized") is True,
                 "independent_department_grant_missing")
        self.report["expected_checked"] = len(self.models)
        self.report["plaza_dates"] = dict(Counter(date_info(self.catalog[k]) for k in self.models))

    def assert_checked(self, enterprise_enabled, dept_enabled):
        rows = self.ctx.last_response.json()["data"]
        departments = self.indexed("department", rows, "deptId")
        need(self.dept in departments, "current_department_missing")
        vendor_guard(rows, self.vendor)
        for department in rows:
            vendor_guard(department["children"], self.vendor)
        try:
            matrix = scope.scope(self.company_rows, rows)
        except scope.Blocked as exc:
            raise Failed("inconsistent_department_matrix") from exc
        self.report.update(checked=matrix["checked"], unchecked=matrix["unchecked"],
                           departments=matrix["departments"], controls=matrix["controls"],
                           matrix_id_types=matrix["id_types"])
        self.report["strict_int64"] &= matrix["strict_int64"]
        children = self.indexed("target", departments[self.dept]["children"], "modelId")
        for key, model in self.models.items():
            check(model["enterpriseEnabled"] is enterprise_enabled and
                  children[key]["enterpriseEnabled"] is enterprise_enabled and
                  children[key]["deptEnabled"] is dept_enabled, "expected_checked")
        self.report["matched"] = len(children)

    def match_personal(self, channel):
        rows = self.ctx.last_response.json()["data"]
        own = self.indexed("personal", rows, "id")
        list(self._catalog_anchors())
        self.bound = []
        for key, model in self.models.items():
            check(key in own, "missing_personal_model")
            item = own[key]
            vendor_guard([item], self.vendor, channel)
            check(item.get("modelType") == channel and item.get("status") == "LISTED",
                  "personal_scope")
            metadata(model, item)
            check(type(item.get("authorized")) is bool, "personal_flag")
            self.bound.append(item)
        self.report.update(matched=len(self.bound), personal_extra=len(own)-len(self.bound),
                           first_same=next(iter(self.models)) == next(iter(own)),
                           personal_dates=dict(Counter(map(date_info, self.bound))))

    def extract_personal(self, step, run_case):
        from types import SimpleNamespace
        values = []
        for row in self.bound:
            self.ctx.last_response = SimpleNamespace(json=lambda: {"data": [row]})
            run_case(self, {"steps": [step]})
            value = self.ctx.get_var("authorized")
            check(type(value) is bool and value is row["authorized"], "extraction")
            values.append(value)
        need(values, "empty_personal")
        self.report["authorized"] = values
