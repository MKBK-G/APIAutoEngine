"""Offline semantics for two RV and four 00 YAMLs. No transport or stored samples."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
import re

from core.context import TestContext
from keywords.assertions import AssertKeywords
from keywords.model_wire import VENDORS, list_filter, strict_id
from keywords.variables import VariableKeywords
from keywords.vendor_overview import kind, MISSING, exact
from keywords.model_scenes import Reply, check, need, strict_request
from core.scope_supplement import identifier

LOG = {"API-RV-O-" + k + "-LOG": v for k, v in VENDORS.items() if k in ("TX", "ALI")}
CARD = {k[:-4]: v for k, v in LOG.items()}
LIST = {"API-00-O-" + k: v for k, v in VENDORS.items()}
DETAIL = {k + "-DETAIL": v for k, v in LIST.items()}
SOURCES = {"API-R-RV-" + k: ("API-RV-O-" + k + "-LOG", "API-RV-O-" + k) for k in ("TX", "ALI")}
SOURCES.update({"API-R-00-" + k: ("API-00-O-" + k, "API-00-O-" + k + "-DETAIL") for k in VENDORS})
METHODS = {"sync_page", "overview_scope", "assert_difference", "select_listed",
           "compare_selected", "require_effective", "assert_int64"}


@dataclass(frozen=True, eq=False, repr=False)
class Batch:
    """An identity token, even if two independent sessions have the same business month."""
    month: str

    def __post_init__(self):
        need(type(self.month) is str and re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", self.month),
             "invalid_month")


def request_for(name, run, page=1, target=None):
    need(type(run) is Batch and type(page) is int and page >= 1, "invalid_run_or_page")
    if name in LIST:
        need(target is None and (LIST[name] == VENDORS["TX"] or page <= 3), "page_scope")
        return dict(list_filter(LIST[name]), pageNum=page)
    need(page == 1, "no_extra_pages")
    if name in DETAIL:
        identifier(target, Counter())
        return {"id": target}  # in-memory binding of the path variable only
    need(target is None, "unexpected_target")
    if name in LOG:
        return dict(pageNum=1, pageSize=10, cloudVendor=LOG[name])
    need(name in CARD, "unknown_source")
    return dict(cloudVendor=CARD[name], billMonth=run.month, platform=1)


def validate(item, run, name, page=1, target=None):
    need(type(item) is Reply and item.run is run and item.company is None and item.source == name,
         "cross_run_or_source")
    need(strict_request(item.params, request_for(name, run, page, target)), "request_scope")
    check(exact(item.status_code, 200) and type(item.body) is dict and exact(item.body.get("code"), 200),
          "transport_or_code")
    return item.body.get("data")


def page_rows(reply, run, name, number, prior=None):
    rows = validate(reply, run, name, number)
    n = reply.body.get("total")
    check(type(n) is int and 0 <= n < 2**63 and (prior is None or prior == n), "total_type_or_drift")
    offset = (number - 1) * 10
    check(type(rows) is list and (number == 1 or offset < n) and len(rows) == min(n - offset, 10),
          "incomplete_page")
    check(all(type(row) is dict for row in rows), "invalid_row")
    return rows, n


def date_kind(row):
    raw = row.get("effectiveDate", MISSING)
    state = kind(raw)
    if state != "string":
        return state if state in ("null", "missing", "blank", "empty") else "wrong_type"
    day = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    clock = r"[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"
    zone = r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
    try:
        if re.fullmatch(day, raw):
            date.fromisoformat(raw)
            return "date"
        if re.fullmatch(day + clock + zone, raw):
            return "offset" if datetime.fromisoformat(raw).tzinfo else "naive"
    except ValueError:
        pass
    return "invalid"


VALID = {"date", "offset", "naive"}


@dataclass(frozen=True, repr=False)
class Sample:
    page: int
    row: int
    data: dict


class Selection:
    """Shared by the only transport planner and the independent YAML replay."""

    def __init__(self, name, run, info):
        self.name, self.run, self.report = name, run, info
        self.seen = set()
        self.first = self.dated = self.total = None
        self.pages = 0
        self.more = True
        info.update(strict_int64=True, date_types=Counter(), id_types=Counter(), functional="blocked")

    def add(self, reply):
        need(self.more, "extra_page")
        self.pages += 1
        rows, self.total = page_rows(reply, self.run, self.name, self.pages, self.total)
        out = self.report
        out.update(pages=self.pages, total=self.total)
        if not rows:
            out["strict_int64"] = None
        for pos, row in enumerate(rows, 1):
            check(row.get("cloudVendor") == LIST[self.name] and row.get("status") == "LISTED",
                  "listing_scope")
            value = row.get("id", MISSING)
            out["strict_int64"] &= strict_id(value)
            out["id_types"][kind(value)] += 1
            identifier(value, Counter())
            # Different JSON types with one path segment are ambiguous, never joined.
            need(str(value) not in self.seen, "duplicate_path")
            self.seen.add(str(value))
            date_type = date_kind(row)
            out["date_types"][date_type] += 1
            if self.first is None:
                self.first = Sample(self.pages, pos, row)
            if self.dated is None and date_type in VALID:
                self.dated = self.first if self.first.data is row else Sample(self.pages, pos, row)
        self.more = (self.dated is None and len(self.seen) < self.total and
                     (LIST[self.name] == VENDORS["TX"] or self.pages < 3))
        out.update(covered=len(self.seen), reused=self.dated is not None and self.dated is self.first,
                   all_listed_strict=out["strict_int64"])

    def samples(self):
        need(self.pages and not self.more, "incomplete_selection")
        need(self.first is not None, "empty_inventory")
        return ([self.first, self.dated] if self.dated and self.dated is not self.first else [self.first])


def number(value):
    if type(value) not in (int, Decimal):
        return None
    n = Decimal(value)
    if not n.is_finite() or len(n.as_tuple().digits) > 96 or abs(n.as_tuple().exponent) > 96:
        return None
    return Fraction(n)


def formula(item):
    p, v, d = (number(item.get(k)) for k in ("platformCost", "vendorCost", "costDiff"))
    return None if None in (p, v, d) else v - p == d


def comparison(sample, detail, info):
    row = sample.data
    left, right = row.get("id", MISSING), detail.get("id", MISSING)
    a, b = date_kind(row), date_kind(detail)
    x, y = row.get("effectiveDate", MISSING), detail.get("effectiveDate", MISSING)
    id_ok = exact(left, right)
    fields = ("cloudVendor", "status", "modelCode", "capability", "modelType")
    metadata = (id_ok and row.get("modelType") in ("NORMAL", "API")
                and row.get("capability") in ("TEXT", "IMAGE", "AUDIO", "VIDEO")
                and all(type(row.get(k)) is str and row[k].strip() and row[k] == detail.get(k)
                        for k in fields)
                and type(detail.get("billingMode")) is str and bool(detail["billingMode"].strip()))
    info["strict_int64"] &= strict_id(right)
    return dict(page=sample.page, row=sample.row, list_id=kind(left), detail_id=kind(right),
                list_strict=strict_id(left), detail_strict=strict_id(right),
                id_equal=id_ok, metadata=metadata, list_date=a, detail_date=b,
                list_date_type=kind(x), detail_date_type=kind(y),
                vendor_equal=row.get("cloudVendor") == detail.get("cloudVendor"),
                listed=detail.get("status") == "LISTED",
                date_comparable=a in VALID and b in VALID,
                date_type_equal=type(x) is type(y) if MISSING not in (x, y) else None,
                valid_equal=a in VALID and b in VALID and exact(x, y))


class OpsAssertions(AssertKeywords, VariableKeywords):
    def __init__(self, name, responses, report):
        self.ctx = TestContext({})
        self.report, self.responses = report, responses
        self.first, self.second = SOURCES[name]
        first = responses[self.first]
        if self.first in LIST:
            need(type(first) in (list, tuple) and first, "missing_pages")
            first = first[0]
        need(type(first) is Reply and type(first.run) is Batch, "untagged")
        self.run = first.run
        if self.first in LOG:
            report.update(request_scope=False, response_scope=False, diff_extracted=False)

    def bind(self, source):
        item = self.responses.get(source)
        need(item is not None, "missing_source")
        if source in LIST or source in DETAIL:
            need(type(item) in (list, tuple) and item, "missing_sample")
            item = item[0]
        target = self.selection.first.data["id"] if source in DETAIL else None
        validate(item, self.run, source, target=target)
        self.ctx.last_response = item

    def sync_page(self, vendor):
        rows, n = page_rows(self.ctx.last_response, self.run, self.first, 1)
        self.report.update(log_total=n, log_rows=len(rows), period=self.run.month)
        need(rows, "missing_sync")
        check(vendor == LOG[self.first] and all(r.get("cloudVendor") == vendor for r in rows),
              "sync_vendor")
        self.report["same_month_success"] = sum(r.get("status") == "SUCCESS" and
                                               r.get("billMonth") == self.run.month for r in rows)
        self.report["first_success"] = rows[0].get("status") == "SUCCESS"
        check(rows[0].get("billMonth") == self.run.month, "first_period")

    def overview_scope(self, vendor, platform):
        need(vendor == CARD[self.second] and exact(platform, 1), "overview_plan")
        card = self.ctx.last_response.body["data"]
        need(type(card) is dict, "no_overview")
        value = card.get("platform", MISSING)
        rows = card.get("monthRows", MISSING)
        one = type(rows) is list and len(rows) == 1 and type(rows[0]) is dict
        row = rows[0] if one else {}
        info = self.report
        amounts = ("platformCost", "vendorCost", "costDiff")
        pairs = [(number(card.get(key)), number(row.get(key))) for key in amounts]
        equal = all(x == y for x, y in pairs) if all(None not in pair for pair in pairs) else None
        info.update(request_scope=True, vendor_equal=card.get("cloudVendor") == vendor,
                    month_equal=card.get("billMonth") == self.run.month,
                    platform_type=kind(value), platform_equal=exact(value, platform),
                    connected_bool=type(card.get("connected")) is bool,
                    diff_type=kind(card.get("costDiff", MISSING)), formula=formula(card),
                    row_count=len(rows) if type(rows) is list else None,
                    row_month_equal=one and row.get("billMonth") == self.run.month,
                    row_amounts_equal=equal,
                    row_platform_type=kind(row.get("platform", MISSING)),
                    row_scope=one and row.get("billMonth") == self.run.month
                    and exact(row.get("platform"), platform) and row.get("cloudVendor", vendor) == vendor,
                    row_formula=formula(row))
        info["response_scope"] = info["vendor_equal"] and info["month_equal"] and info["platform_equal"]
        check(info["vendor_equal"], "overview_vendor")

    def assert_jsonpath(self, path, expected):
        # JSON equality is type-sensitive, especially for true, 1 and 1.0.
        if path == "$.data.platform":
            check(exact(expected, 1) and self.report["platform_equal"], "response_platform")
        super().assert_jsonpath(path, expected)

    def extract(self, name, jsonpath):
        super().extract(name, jsonpath)
        if name == "period":
            self.report["period_extracted"] = exact(self.ctx.get_var(name), self.run.month)
        if name == "diff":
            check(number(self.ctx.get_var(name)) is not None, "invalid_amount")

    def assert_difference(self, field):
        info = self.report
        value = self.ctx.get_var(field)
        info["diff_extracted"] = number(value) is not None
        check(info["response_scope"] and info["connected_bool"], "overview_scope")
        check(info["diff_extracted"] and info["formula"] is True, "amount_or_formula")
        if info["row_count"] != 0:
            check(info["row_scope"] and info["row_formula"] is True and
                  info["row_amounts_equal"] is True, "month_row")

    def select_listed(self, vendor, status, page_size):
        need(vendor == LIST[self.first] and status == "LISTED" and exact(page_size, 10), "listing_plan")
        self.selection = Selection(self.first, self.run, self.report)
        for page in self.responses[self.first]:
            self.selection.add(page)
        self.samples = self.selection.samples()

    def compare_selected(self, vendor, status):
        need(vendor == DETAIL[self.second] and status == "LISTED", "detail_plan")
        check(exact(self.ctx.get_var("model"), self.samples[0].data["id"]), "first_extract")
        details = self.responses[self.second]
        need(len(details) == len(self.samples), "detail_count")
        info = self.report
        for key, row, item in zip(("first", "dated"), self.samples, details):
            detail = validate(item, self.run, self.second, target=row.data["id"])
            need(type(detail) is dict, "detail_shape")
            info[key] = comparison(row, detail, info)
        if info["reused"]:
            info["dated"] = info["first"].copy()
        if not all(info[k]["metadata"] for k in ("first", "dated") if k in info):
            info["functional"] = "fail"
            check(False, "model_identity_or_metadata")

    def require_effective(self, exact):
        info = self.report
        need("dated" in info, "no_eligible_date")
        if exact is not True or not info["dated"]["valid_equal"]:
            info["functional"] = "fail"
            check(False, "effective_date")
        info["functional"] = "pass"

    def assert_int64(self, positive):
        check(positive is True and self.report["strict_int64"], "strict_int64")
