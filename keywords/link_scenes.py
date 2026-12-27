"""Typed joins for the six link YAMLs. All selectors run before the dependent GET/POST."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
import re

from core.context import TestContext
from keywords.assertions import AssertKeywords
from keywords.variables import VariableKeywords
from keywords.entry_readonly import id_kind
from keywords.recharge_readonly import valid_order
from keywords.vendor_overview import MISSING, kind, exact
from core.history_link import local_time, ops_query, text
from keywords.model_scenes import Reply, check, need, strict_request
from keywords.ops_scenes import number
from core.scope_supplement import identifier, index

SAME, ORDER, ZERO = "API-R-01-SAME", "API-R-02-ORDER", "API-R-03-ZERO"
CURRENT, QUOTA, OPS = "API-A-E", "API-03-E-LIST", "API-04-O-TX"
APPLY, COMPANY = "API-01-O", "API-01-O-LINK"
PAID, DETAIL = "API-02-O", "API-02-O-DETAIL"
BILL = {"API-R-04I-BILL": ("IMAGE", "FAILED"), "API-R-04T-BILL": ("TEXT", "SUCCESS"),
        "API-R-04V-BILL": ("VIDEO", "SUCCESS")}
SOURCES = {SAME: (APPLY, COMPANY), ORDER: (PAID, DETAIL), ZERO: (CURRENT, QUOTA)}
for name in BILL:
    prefix = "API-" + name.split("-")[2] + "-E"
    SOURCES[name] = (CURRENT, prefix, prefix + "-COST", OPS)
CALLS = {SOURCES[name][1]: fields for name, fields in BILL.items()}
COSTS = {k + "-COST": v[0] for k, v in CALLS.items()}
OPS_SOURCES = {APPLY, COMPANY, PAID, DETAIL, OPS}
METHODS = {"select_application", "linked_company", "select_order", "linked_order", "select_zero",
           "take_field", "verify_tenant", "call_page", "match_cost", "linked_bill", "strict_links"}
PAGE = {"pageNum": 1, "pageSize": 10}


@dataclass(frozen=True, eq=False, repr=False)
class Batch:
    today: date

    def __post_init__(self):
        need(type(self.today) is date, "batch_day")


def request_for(name, tenant=None, target=None):
    if name in (APPLY, COMPANY, PAID, DETAIL):
        need(tenant is None, "operator_scope")
    else:
        identifier(tenant, Counter())
    if name == COMPANY:
        identifier(target, Counter())
        return {"id": target}
    if name == DETAIL:
        need(valid_order(target), "invalid_order")
        return {"rechargeRecordId": target}
    if name == OPS:
        need(text(target), "invalid_call")
        # Serialize only the company request parameter as int64. Never cast returned identifiers.
        return ops_query({"callId": target}, tenant)
    need(target is None, "extra_target")
    if name == APPLY:
        return dict(PAGE, auditStatus="APPROVED")
    if name == PAID:
        return dict(PAGE, status="CONFIRMED")
    if name == CURRENT:
        return None
    if name == QUOTA:
        return {}
    if name in CALLS:
        cap, status = CALLS[name]
        return dict(PAGE, modelType="NORMAL", capability=cap, callStatus=status)
    need(name in COSTS, "unknown_source")
    return dict(PAGE, modelType="NORMAL", capability=COSTS[name])


def validate(item, run, name, tenant, target=None):
    need(type(item) is Reply and item.source == name and item.run is run and type(run) is Batch,
         "different_batch_or_source")
    need(exact(item.company, tenant), "different_tenant")
    need(strict_request(item.params, request_for(name, tenant, target)), "request_mismatch")
    check(exact(item.status_code, 200) and type(item.body) is dict and exact(item.body.get("code"), 200),
          "response_status")
    data = item.body.get("data")
    need(data is not None, "missing_data")
    return data


def page(item, info, label):
    rows = item.body["data"]
    total = item.body.get("total")
    check(type(total) is int and 0 <= total < 2**63 and type(rows) is list and
          len(rows) == min(item.params["pageSize"], total) and all(type(r) is dict for r in rows),
          "invalid_page")
    info[label] = len(rows)
    return rows


def strict(info, row, *keys):
    for key in keys:
        info.setdefault("identifier_types", {}).setdefault(key, {})
        types = info["identifier_types"][key]
        field_type = kind(row.get(key, MISSING))
        types[field_type] = types.get(field_type, 0) + 1
        identifier(row.get(key), Counter())
        info["strict_ids"] = info.get("strict_ids", True) and type(row[key]) is int


def segment(row, key):
    value = row.get(key)
    if id_kind(value) in ("integer", "decimal_text"):
        return str(value)  # detect ambiguous path aliases only
    return None


def application(item, info):
    rows = page(item, info, "applications")
    check(all(r.get("auditStatus") == "APPROVED" for r in rows), "approval_filter")
    companies = Counter(segment(r, "companyId") for r in rows)
    applications = Counter(segment(r, "id") for r in rows)
    info["application_types"] = dict(Counter(kind(r.get("id", MISSING)) for r in rows))
    info["company_types"] = dict(Counter(kind(r.get("companyId", MISSING)) for r in rows))
    for position, row in enumerate(rows, 1):
        key, owner = segment(row, "id"), segment(row, "companyId")
        if key and owner and companies[owner] == applications[key] == 1:
            info["selected"] = position
            strict(info, row, "companyId", "id")
            need(text(row.get("companyName")), "missing_company_anchor")
            return row
    need(False, "no_unique_approved_company")


def sequence(value):
    return type(value) is int and 0 < value < 2**31


def paid(item, info):
    rows = page(item, info, "orders")
    check(all(r.get("status") == "CONFIRMED" for r in rows), "confirmation_filter")
    info["sequence_types"] = dict(Counter(kind(r.get("submissionSequence", MISSING)) for r in rows))
    ids = Counter(r["rechargeRecordId"] for r in rows if valid_order(r.get("rechargeRecordId")))
    info["owner_types"] = dict(Counter(kind(r.get("companyId", MISSING)) for r in rows))
    info["valid_rounds"] = sum(sequence(r.get("submissionSequence")) for r in rows)
    need(info["valid_rounds"], "missing_or_invalid_round")
    for position, row in enumerate(rows, 1):
        order = row.get("rechargeRecordId")
        if valid_order(order) and ids[order] == 1 and sequence(row.get("submissionSequence")):
            info["selected"] = position
            strict(info, row, "companyId")
            need(all(number(row.get(k)) is not None for k in ("rechargeAmount", "convertedPoints")),
                 "invalid_amount_or_points")
            return row
    need(False, "no_unique_order")


def zero(rows, tenant, info):
    departments, types = index(rows, "deptId")
    info.update(departments=len(departments), dept_types=dict(types), unlimited=0, zero=0,
                positive=0, invalid=0, quota_types=dict(Counter(kind(r.get("assignedPointsQuota", MISSING))
                                                              for r in rows)))
    wanted = None
    for position, row in enumerate(rows, 1):
        check(exact(row.get("companyId"), tenant), "quota_owner")
        strict(info, row, "companyId", "deptId")
        members = row.get("memberCount")
        check(type(members) is int and 0 <= members < 2**31, "member_count")
        flag = row.get("assignedPointsQuotaUnlimited")
        amount = number(row.get("assignedPointsQuota"))
        if flag is True:
            info["unlimited"] += 1
        elif flag is not False or amount is None or amount < 0:
            info["invalid"] += 1
        elif amount == 0:
            info["zero"] += 1
            if wanted is None:
                wanted = row
                info["selected"] = position
        else:
            info["positive"] += 1
    need(wanted is not None, "no_explicit_zero")
    check(info["invalid"] == 0, "invalid_limit")
    return wanted


def call_index(item, cap, status, info, label):
    rows = page(item, info, label)
    mapping = {}
    for pos, row in enumerate(rows, 1):
        check(row.get("capability") == cap and row.get("modelType") == "NORMAL", "ability_or_channel")
        if status is not None:
            check(row.get("callStatus") == status, "call_status")
        if "companyId" in row:
            check(exact(row["companyId"], item.company), "company_mismatch")
        key = row.get("callId")
        need(text(key), "missing_or_invalid_call_id")
        need(key not in mapping, "duplicate_call_id")
        mapping[key] = (pos, row)
    return mapping


def business_day(row):
    raw = row.get("callTime")
    need(text(raw) and not re.search(r"[+-](?:2[4-9]|[3-9][0-9]):[0-9]{2}$|[+-][0-9]{2}:[6-9][0-9]$", raw),
         "invalid_clock")
    return local_time(raw).date()


def usable(row):
    method = row.get("settlementMethod")
    points = number(row.get("pointsConsumption"))
    need(type(method) is int and method in (0, 1, 2), "missing_or_invalid_method")
    need(points is not None and points >= 0, "missing_or_invalid_points")
    return method, points


def matches(first, other, info):
    method, amount = usable(first)
    second, points = usable(other)
    info.update(same_day=business_day(first) == business_day(other),
                method_equal=method == second, points_equal=amount == points)
    check(info["same_day"] and info["method_equal"] and info["points_equal"], "billing_conflict")


def match_pair(calls, costs, run, info):
    common = [k for k in calls if k in costs]
    info["common"] = len(common)
    need(common, "no_common_call")
    # Identity is fixed by the original call order, before reading outcomes.
    (i, original), (j, expense) = calls[common[0]], costs[common[0]]
    info.update(selected=i, cost_row=j)
    for row in (original, expense):
        if "cloudVendor" in row:
            check(row["cloudVendor"] == "TENCENT_CLOUD", "enterprise_vendor")
    if "callStatus" in expense:
        check(expense["callStatus"] == original["callStatus"], "cost_status")
    matches(original, expense, info)
    info["enterprise_matched"] = True
    day = business_day(original)
    info["within_window"] = run.today - timedelta(days=6) <= day <= run.today
    need(info["within_window"], "outside_original_window")
    return original


class LinkAssertions(AssertKeywords, VariableKeywords):
    def __init__(self, name, responses, report):
        self.ctx = TestContext({})
        self.name = name
        self.responses, self.report = responses, report
        anchor = responses[SOURCES[name][0]]
        need(type(anchor) is Reply, "untagged")
        self.run, self.tenant = anchor.run, anchor.company
        self.target = None
        self.report.update(functional="blocked", extracted=[])

    def bind(self, source):
        item = self.responses.get(source)
        need(item is not None, "missing_source")
        self.data = validate(item, self.run, source, self.tenant, self.target)
        self.ctx.last_response = item

    def verify_tenant(self, role):
        need(type(self.data) is dict and self.data.get("role") == role == "ENTERPRISE_ADMIN"
             and self.data.get("status") == "NORMAL" and exact(self.data.get("companyId"), self.tenant),
             "invalid_identity")
        strict(self.report, self.data, "companyId")

    def take_field(self, name, field):
        value = self.selected.get(field)
        need(value is not None, "missing_extract")
        if name in ("spent", "remaining"):
            n = number(value)
            need(n is not None, "quota_readback_missing")
            self.report[name] = "zero" if n == 0 else "nonzero"
        self.ctx.set_var(name, value)
        self.report["extracted"].append(name)

    def select_application(self, status):
        check(status == "APPROVED", "invalid_plan")
        self.selected = application(self.ctx.last_response, self.report)
        self.target = self.selected["companyId"]

    def linked_company(self, status):
        detail = self.data
        need(type(detail) is dict, "missing_company_detail")
        strict(self.report, detail, "id")
        self.report.update(same_owner=exact(detail.get("id"), self.ctx.get_var("cid")),
                           name_equal=detail.get("companyName") == self.selected["companyName"],
                           approved=detail.get("auditStatus") == status == "APPROVED",
                           valid_state=detail.get("status") in ("NORMAL", "DISABLED", "FROZEN"))
        check(all(self.report[k] for k in ("same_owner", "name_equal", "approved", "valid_state")),
              "company_conflict")

    def select_order(self, status):
        check(status == "CONFIRMED", "invalid_plan")
        self.selected = paid(self.ctx.last_response, self.report)
        self.target = self.selected["rechargeRecordId"]

    def linked_order(self, status):
        rows = self.data
        need(type(rows) is list and rows and all(type(r) is dict for r in rows), "no_detail")
        self.report["detail_rows"] = len(rows)
        check(all(exact(r.get("rechargeRecordId"), self.ctx.get_var("rechargeRecordId")) and
                  exact(r.get("companyId"), self.selected["companyId"]) for r in rows), "wrong_order_or_owner")
        need(all(sequence(r.get("submissionSequence")) for r in rows), "missing_detail_round")
        found = [r for r in rows if exact(r["submissionSequence"], self.ctx.get_var("submissionSequence"))]
        need(len(found) == 1, "no_unique_submission")
        previous = found[0]
        strict(self.report, previous, "companyId")
        check(previous.get("status") == status == "CONFIRMED", "detail_status")
        self.report.update(same_submission=True,
                           amount_equal=number(previous.get("rechargeAmount")) ==
                           number(self.ctx.get_var("rechargeAmount")),
                           points_equal=number(previous.get("convertedPoints")) ==
                           number(self.ctx.get_var("convertedPoints")))
        check(self.report["amount_equal"] and self.report["points_equal"], "money_conflict")

    def select_zero(self, unlimited, limit):
        check(unlimited is False and exact(limit, 0), "invalid_plan")
        self.selected = zero(self.data, self.tenant, self.report)

    def call_page(self, channel, capability, status):
        check(channel == "NORMAL" and BILL[self.name] == (capability, status), "invalid_plan")
        self.calls = call_index(self.ctx.last_response, capability, status, self.report, "calls")

    def match_cost(self, channel, capability):
        check(channel == "NORMAL" and BILL[self.name][0] == capability, "invalid_plan")
        expenses = call_index(self.ctx.last_response, capability, None, self.report, "costs")
        self.selected = match_pair(self.calls, expenses, self.run, self.report)
        self.target = self.selected["callId"]

    def linked_bill(self, vendor, status, channel):
        item = self.ctx.last_response
        rows = page(item, self.report, "ops_rows")
        need(item.body["total"] == 1 and len(rows) == 1, "operator_not_unique")
        row = rows[0]
        self.report.update(same_owner=exact(row.get("companyId"), self.tenant),
                           same_call=exact(row.get("callId"), self.ctx.get_var("cid")),
                           vendor_match=row.get("cloudVendor") == vendor == "TENCENT_CLOUD",
                           status_match=row.get("callStatus") == status == BILL[self.name][1])
        check(all(self.report[k] for k in ("same_owner", "same_call", "vendor_match", "status_match"))
              and row.get("modelType") == channel == "NORMAL", "operator_scope")
        if "capability" in row:
            check(row["capability"] == BILL[self.name][0], "operator_ability")
        self.report["operator_id_type"] = kind(row.get("id", MISSING))
        strict(self.report, row, "companyId", "id")
        matches(dict(self.selected, settlementMethod=self.ctx.get_var("method"),
                     pointsConsumption=self.ctx.get_var("pts")), row, self.report)

    def strict_links(self, positive):
        self.report["functional"] = "pass"
        check(positive is True and self.report.get("strict_ids") is True, "strict_int64")
