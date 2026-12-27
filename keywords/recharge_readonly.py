"""One confirmed page and at most one detail. No credentials, persistence or logging."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
import re


PAGE = "/ops/rechargeRecord/page"
DETAIL = "/ops/rechargeRecord/detail"
ORDER = "rechargeRecordId"
SEQ = "submissionSequence"
OWNER = "companyId"
AMOUNT = "rechargeAmount"
POINTS = "convertedPoints"
FIELDS = (ORDER, SEQ, OWNER, AMOUNT, POINTS, "status")
FILTER = {"pageNum": 1, "pageSize": 10, "status": "CONFIRMED"}
MISSING = object()


class RechargeStop(Exception):
    """Only fixed diagnostic labels are allowed."""


def require(ok, category):
    if not ok:
        raise RechargeStop(category)


def project_response(raw):
    """Discard voucher, operator, contact, timestamps and other unused fields during decoding."""
    keep = set(FIELDS) | {"code", "data", "total"}

    def selected(pairs):
        result = {}
        for key, value in pairs:
            if key in keep:
                require(key not in result, "ambiguous_json")
                result[key] = value
        return result

    def reject_constant(_):
        raise RechargeStop("invalid_number")

    try:
        result = json.loads(raw, parse_float=Decimal, parse_constant=reject_constant,
                            object_pairs_hook=selected)
    except (ValueError, TypeError, InvalidOperation, RecursionError):
        result = None
    require(type(result) is dict, "invalid_json")
    return result


def kind(value):
    if value is MISSING:
        return "missing"
    if value is None:
        return "null"
    if type(value) is str:
        if not value:
            return "empty"
        return "string" if value.strip() else "blank"
    return {int: "integer", Decimal: "number", bool: "boolean",
            list: "array", dict: "object"}.get(type(value), "other")


def valid_order(value):
    return (type(value) is str and 0 < len(value) <= 128 and value.isprintable()
            and value == value.strip())


def integer(value, bits):
    return type(value) is int and -(1 << (bits - 1)) <= value < (1 << (bits - 1))


def number(value):
    return type(value) is int or (type(value) is Decimal and value.is_finite())


def strict(row):
    return {ORDER: valid_order(row.get(ORDER)), SEQ: integer(row.get(SEQ), 32),
            OWNER: integer(row.get(OWNER), 64), AMOUNT: number(row.get(AMOUNT)),
            POINTS: number(row.get(POINTS)), "status": row.get("status") in
            ("PENDING_CHECK", "CONFIRMED", "REJECTED")}


def identifier(value, bits):
    """Recognition for comparison only. Never use the company or sequence as a query."""
    if type(value) is str and re.fullmatch(r"0|[1-9][0-9]{0,18}", value):
        value = int(value)
    if integer(value, bits) and value >= 0:
        return value
    return None


def describe(rows):
    counts = {key: dict(Counter(kind(r.get(key, MISSING)) for r in rows)) for key in FIELDS}
    checks = [strict(r) for r in rows]
    return {"types": counts,
            "strictCounts": {key: sum(check[key] for check in checks) for key in FIELDS}}


def same_quantity(left, right):
    if number(left) and number(right):
        return left == right
    # Do not assume the units or parse formatted payment strings as numbers.
    return None


class RechargeKeywords:
    """One use per authenticated exchange. Nothing in the report contains a record value."""
    def __init__(self, exchange, report):
        self._exchange = exchange
        self._out = report
        self._started = False
        self._sample = None

    def _read(self, label, path, params):
        http, body = self._exchange("GET", path, params)
        code = body.get("code") if type(body) is dict else None
        self._out[label + "Http"] = http
        self._out[label + "Code200"] = type(code) is int and code == 200
        require(http == 200 and self._out[label + "Code200"], label + "_response")
        rows = body.get("data")
        require(type(rows) is list and all(type(r) is dict for r in rows), label + "_shape")
        self._out[label] = describe(rows)
        return rows, body.get("total")

    def confirmed_page(self, params):
        require(not self._started, "no_repeat")
        self._started = True
        require(params == FILTER and type(params["pageNum"]) is int and type(params["pageSize"]) is int,
                "invalid_filters")
        rows, total = self._read("page", PAGE, params)
        report = self._out["page"]
        report["paging"] = integer(total, 64) and total >= 0 and len(rows) == min(total, params["pageSize"])
        report["confirmed"] = sum(r.get("status") == "CONFIRMED" for r in rows)
        report["count"] = len(rows)
        require(report["paging"], "invalid_paging")
        require(report["confirmed"] == len(rows), "unexpected_status")
        require(rows, "empty_page")
        report["firstTypes"] = {k: kind(rows[0].get(k, MISSING)) for k in FIELDS}
        report["firstStrict"] = strict(rows[0])
        # The detail query accepts the order alone. Different submissions of the
        # same order on this page still disqualify that entire order.
        counts = Counter(str(r[ORDER]) for r in rows if type(r.get(ORDER)) in (str, int, Decimal))
        candidates = [r for r in rows if valid_order(r.get(ORDER)) and counts[r[ORDER]] == 1
                      and identifier(r.get(OWNER), 64) is not None]
        require(candidates, "no_unique_order")
        # Prefer complete data. A missing sequence never matches another missing value.
        sample = next((r for r in candidates if identifier(r.get(SEQ), 32) is not None
                       and number(r.get(AMOUNT)) and number(r.get(POINTS))), candidates[0])
        self._sample = {k: sample.get(k) for k in FIELDS}
        report.update(uniqueOrder=True, selectedFirst=sample is rows[0], selectedStrict=strict(sample))

    def same_order_history(self):
        require(self._sample is not None, "no_sample")
        sample, self._sample = self._sample, None
        rows, _ = self._read("detail", DETAIL, {ORDER: sample[ORDER]})
        report = self._out["detail"]
        require(rows, "empty_history")
        report["orderOnly"] = all(r.get(ORDER) == sample[ORDER] for r in rows)
        require(report["orderOnly"], "different_order")
        sequence = identifier(sample[SEQ], 32)
        matches = [r for r in rows if sequence is not None and identifier(r.get(SEQ), 32) == sequence]
        report["singleHistoryRow"] = len(rows) == 1
        report["uniqueSequence"] = len(matches) == 1
        require(len(matches) == 1 or len(rows) == 1, "ambiguous_submission")
        linked = matches[0] if matches else rows[0]
        report["selectedStrict"] = strict(linked)
        report["selectedTypes"] = {k: kind(linked.get(k, MISSING)) for k in FIELDS}
        other_sequence = identifier(linked.get(SEQ), 32)
        report["matches"] = {
            "order": sample[ORDER] == linked.get(ORDER),
            "sequence": sequence == other_sequence if None not in (sequence, other_sequence) else None,
            "company": identifier(sample[OWNER], 64) == identifier(linked.get(OWNER), 64),
            "confirmed": linked.get("status") == "CONFIRMED",
            "amount": same_quantity(sample[AMOUNT], linked.get(AMOUNT)),
            "points": same_quantity(sample[POINTS], linked.get(POINTS)),
        }
        values = report["matches"].values()
        require(False not in values, "history_mismatch")
        require(None not in values, "incomplete_comparison")
