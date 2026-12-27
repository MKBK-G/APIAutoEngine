"""Independent 03M / VISIBLE checks. Only non-identifying aggregates leave this module."""
from collections import Counter
import re


VENDORS = {"TX": "TENCENT_CLOUD", "ALI": "ALIYUN", "VOL": "VOLCENGINE",
           "DX": "DOUXIANG_TECH"}
MAX_ID = (1 << 63) - 1


class Blocked(Exception):
    """Only constant diagnostic labels may be raised here."""


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def identifier(value, counts):
    """Never join via float, text conversion, or Python's True == 1."""
    if type(value) is int:
        require(0 < value <= MAX_ID, "id_range")
        counts["integer"] += 1
    elif type(value) is str:
        require(re.fullmatch(r"[1-9][0-9]{0,18}", value) and
                (len(value) < 19 or value <= str(MAX_ID)), "id_format_or_range")
        counts["string"] += 1
    else:
        raise Blocked("id_type_or_missing")
    return type(value), value


def index(rows, field, *, allow_empty=False):
    require(type(rows) is list and (allow_empty or rows), "empty_or_invalid_list")
    counts = Counter(integer=0, string=0)
    result = {}
    for row in rows:
        require(type(row) is dict, "invalid_row")
        key = identifier(row.get(field), counts)
        require(key not in result, "duplicate_id")
        result[key] = row
    # A single namespace must never contain two representations of one ID.
    # Rendering is used ONLY to reject aliases. All joins use the untouched typed key.
    require(len({str(k[1]) for k in result}) == len(result), "mixed_id_alias")
    return result, counts


def flags(rows, field):
    counts = {"true": 0, "false": 0}
    for row in rows:
        value = row.get(field)
        require(type(value) is bool, "invalid_boolean")
        counts["true" if value else "false"] += 1
    require(sum(counts.values()), "no_flag_sample")
    return counts


def metadata(row, *, capability=False):
    for field in ("modelName", "modelCode"):
        require(type(row.get(field)) is str and row[field].strip(), "missing_metadata")
    if capability:
        require(row.get("capability") in ("IMAGE", "VIDEO", "AUDIO", "TEXT"), "capability")


def same_model(left, right, fields):
    for field in fields:
        require(left[field] == right[field], "model_metadata_conflict")


def coverage(yes, no):
    if yes and no:
        return "both"
    return "missing_positive" if not yes else "missing_negative"


def company_view(rows):
    models, ids = index(rows, "modelId")
    enabled = flags(rows, "enterpriseEnabled")
    checked = {}
    mapped = Counter(integer=0, string=0)
    for key, row in models.items():
        metadata(row, capability=True)
        entries, types = index(row.get("enabledDepts"), "deptId", allow_empty=True)
        checked[key] = set(entries)
        mapped.update(types)
    return models, checked, enabled, ids, mapped


def scope(company, departments):
    """Validate both directions of the full department × model relation."""
    models, checked, enabled, model_ids, mapped_ids = company_view(company)
    depts, dept_ids = index(departments, "deptId")
    for selected in checked.values():
        require(selected <= depts.keys(), "unknown_or_mistyped_department")
    child_ids = Counter(integer=0, string=0)
    positive = negative = 0
    for dept, row in depts.items():
        children, types = index(row.get("children"), "modelId")
        child_ids.update(types)
        require(children.keys() == models.keys(), "model_set_or_type_gap")
        for field, flag in (("companyEnabledModelCount", "enterpriseEnabled"),
                            ("enabledModelCount", "deptEnabled")):
            n = row.get(field)
            require(type(n) is int and 0 <= n < 2**31, "count_type_or_range")
            require(n == flags(children.values(), flag)["true"], "count_conflict")
        for key, child in children.items():
            metadata(child, capability=True)
            same_model(models[key], child, ("modelName", "modelCode", "capability"))
            require(models[key]["enterpriseEnabled"] is child["enterpriseEnabled"],
                    "enterprise_flag_conflict")
            expected = dept in checked[key]
            require(child["deptEnabled"] is expected, "mapping_conflict")
            if expected:
                positive += 1
            else:
                negative += 1
    require(positive + negative == len(models) * len(depts) > 0, "incomplete_matrix")
    first = departments[0]["children"][0]
    types = dict(model=model_ids, child=child_ids, dept=dept_ids, mapped=mapped_ids)
    return dict(models=len(models), departments=len(depts), enterprise=enabled,
                checked=positive, unchecked=negative, controls=coverage(positive, negative),
                first_same=first["modelId"] == company[0]["modelId"],
                first_checked=first["deptEnabled"], id_types=types,
                strict_int64=not any(v["string"] for v in types.values()))


def visible(company, personal):
    """TX scope and the administrator's own list have different universes."""
    models, model_ids = index(company, "modelId")
    own, own_ids = index(personal, "id")
    for row in models.values():
        metadata(row)
    for row in own.values():
        metadata(row)
        require(row.get("status") in ("LISTED", "UNLISTED"), "invalid_status")
    common = [key for key in models if key in own]
    require(len({str(k[1]) for k in models.keys() | own.keys()}) ==
            len(models.keys() | own.keys()), "cross_list_id_type_conflict")
    require(common, "no_exact_match")
    for key in common:
        same_model(models[key], own[key], ("modelName", "modelCode"))
    left = flags((models[k] for k in common), "enterpriseEnabled")
    right = flags((own[k] for k in common), "authorized")
    return dict(company=len(models), personal=len(own), matches=len(common),
                company_only=len(models)-len(common), personal_only=len(own)-len(common),
                tx_coverage="complete" if len(models) == len(common) else "partial",
                first_same=next(iter(models)) == next(iter(own)),
                company_first_in_personal=next(iter(models)) in own,
                personal_first_in_company=next(iter(own)) in models,
                enterprise=flags(company, "enterpriseEnabled"),
                authorized=flags(personal, "authorized"),
                matched_enterprise=left, matched_authorized=right,
                enterprise_controls=coverage(left["true"], left["false"]),
                authorized_controls=coverage(right["true"], right["false"]),
                id_types=dict(model=model_ids, personal=own_ids),
                strict_int64=not (model_ids["string"] or own_ids["string"]))


def sequence(query, results):
    """One authenticated session, one request per vendor/view. Keep TX only for VISIBLE."""
    for code, vendor in VENDORS.items():
        company = query("company", vendor)
        company_view(company)  # stop before requesting children on a malformed prerequisite
        departments = query("department", vendor)
        results[code] = scope(company, departments)
        if code == "TX":
            tx = company
        del company, departments
    results["VISIBLE"] = visible(tx, query("personal", None))
