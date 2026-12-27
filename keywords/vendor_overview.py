"""Read-only L1 overview checks. Return only closed categories and booleans."""
import json
import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction


OVERVIEW = "/ops/vendor-reconciliation/overview"
VENDORS = {"API-RV-O-TX": "TENCENT_CLOUD", "API-RV-O-ALI": "ALIYUN"}
MONTH = "2026-12"
AMOUNTS = ("platformCost", "vendorCost", "costDiff", "minimumRevenue")
DIMENSIONS = ("cloudVendor", "billMonth", "platform")
STATUS = ("BALANCED", "HAS_DIFF")
MISSING = object()
KEEP = {"code", "data", "connected", "settled", "platformName", "monthRows",
        "reconStatus", *AMOUNTS, *DIMENSIONS}


class OverviewStop(Exception):
    """Fixed failure labels only."""


def require(ok, label):
    if not ok:
        raise OverviewStop(label)


def project_response(raw):
    """Do not retain task/batch identifiers, display text, or unexpected fields."""
    def selected(pairs):
        result = {}
        for key, value in pairs:
            if key in KEEP:
                require(key not in result, "ambiguous_json")
                result[key] = value
        return result

    def reject(_):
        raise OverviewStop("invalid_number")

    try:
        result = json.loads(raw, parse_float=Decimal, parse_constant=reject,
                            object_pairs_hook=selected)
    except (ValueError, InvalidOperation, TypeError, RecursionError):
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


def query(vendor):
    require(vendor in VENDORS.values(), "vendor")
    return {"cloudVendor": vendor, "billMonth": MONTH, "platform": 1}


def exact(actual, expected):
    return type(actual) is type(expected) and actual == expected


def _amount(value):
    # Text is diagnostic only. Bound the conversion and use exact arithmetic.
    if type(value) is str:
        if len(value) > 96 or not re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", value):
            return None
        value = Decimal(value)
    if type(value) not in (int, Decimal):
        return None
    n = Decimal(value)
    if not n.is_finite() or len(n.as_tuple().digits) > 96 or abs(n.as_tuple().exponent) > 96:
        return None
    return Fraction(n)


def _inspect(item, expected):
    fields = (*expected, "platformName", "settled", "reconStatus", *AMOUNTS)
    if "cloudVendor" in expected:
        fields += ("connected",)
    types = {k: kind(item.get(k, MISSING)) for k in fields}
    matches = {k: exact(item.get(k), v) for k, v in expected.items()}
    report = {"types": types, "matches": matches,
              "platformTextOne": item.get("platform") == "1",
              "platformNameMatch": item.get("platformName") == "区平台",
              "unsettled": item.get("settled") is False}
    status = item.get("reconStatus")
    report["reconStatus"] = status if status in STATUS else "unknown"
    amounts = {k: _amount(item.get(k)) for k in AMOUNTS}
    report["numeric"] = {k: types[k] in ("integer", "number") for k in AMOUNTS}
    report["amountClass"] = {k: "unavailable" if v is None else "zero" if not v else "nonzero"
                             for k, v in amounts.items()}
    p, v, d = (amounts[k] for k in AMOUNTS[:3])
    report["formula"] = None if None in (p, v, d) else v - p == d
    return report, amounts


def diagnose(http, body, vendor):
    """Legacy assertions and additional strict field checks have independent outcomes."""
    expected = query(vendor)
    code, data = body.get("code", MISSING), body.get("data", MISSING)
    result = {"http": http, "codeType": kind(code), "code200": exact(code, 200),
              "dataType": kind(data), "legacy": False, "strict": False,
              "sample": "unavailable", "originalBillVerified": False}
    if http != 200 or not result["code200"] or type(data) is not dict:
        return result
    top, totals = _inspect(data, expected)
    result["card"] = top
    result["connected"] = data.get("connected") if type(data.get("connected")) is bool else None
    # The original JSONPath keyword uses equality. Do not let e.g. True == 1
    # satisfy the independent Swagger integer check.
    result["legacy"] = (all(data.get(k, MISSING) == v for k, v in expected.items())
                        and result["connected"] is not None)
    result["strict"] = all(top["matches"].values()) and result["connected"] is not None
    rows = data.get("monthRows", MISSING)
    result["rowsType"] = kind(rows)
    if type(rows) is not list:
        return result
    if len(rows) != 1:
        result["sample"] = "multiple" if rows else "no_rows"
        return result
    result["rowType"] = kind(rows[0])
    if type(rows[0]) is not dict:
        result["sample"] = "invalid_row"
        return result
    row, values = _inspect(rows[0], {k: expected[k] for k in ("billMonth", "platform")})
    result["row"] = row
    result["sample"] = "matched" if (all(top["matches"].values()) and
                                     all(row["matches"].values())) else "unconfirmed"
    # An unbound row can show a numerical coincidence only, never same-scope proof.
    result["rawEqual"] = {k: None if None in (values[k], totals[k]) else values[k] == totals[k]
                          for k in AMOUNTS}
    return result
