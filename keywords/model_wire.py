"""Explicitly scoped keywords for a single authenticated list/detail pair.

The injected exchange owns transport and credentials. Only non-identifying
checks go into the case report. No sample is taken from context or old reports.
"""
import re

from core.context import TestContext


VENDORS = {"TX": "TENCENT_CLOUD", "ALI": "ALIYUN", "VOL": "VOLCENGINE", "DX": "DOUXIANG_TECH"}
PAGE = "/ops/model/page"
PREFIX = "/ops/model/"
MAX_ID = (1 << 63) - 1
FIELDS = ("cloudVendor", "modelName", "modelCode", "capability", "status")


class WireBlocked(Exception):
    """Only fixed, non-sensitive reason codes are permitted."""


def require(ok, reason):
    if not ok:
        raise WireBlocked(reason)


def id_type(value):
    return {str: "string", int: "integer", bool: "boolean", float: "number",
            type(None): "null"}.get(type(value), "other")


def strict_id(value):
    return type(value) is int and 0 < value <= MAX_ID


def path_segment(value):
    """A canonical text ID stays byte-for-byte identical. Never parse a float."""
    if strict_id(value):
        return str(value)
    require(type(value) is str and re.fullmatch(r"[1-9][0-9]{0,18}", value), "invalid_id")
    require(len(value) < 19 or value <= str(MAX_ID), "id_out_of_range")
    return value


def list_filter(vendor):
    require(vendor in VENDORS.values(), "unknown_vendor")
    return {"pageNum": 1, "pageSize": 10, "cloudVendor": vendor, "status": "LISTED"}


class ModelWireKeywords:
    def __init__(self, vendor, exchange, used_paths, report):
        self.ctx = TestContext({})
        self._vendor = vendor
        self._exchange = exchange
        self._used = used_paths
        self._report = report
        self._started = False
        self._sample = None

    def _read(self, stage, method, path, payload=None):
        status, body = self._exchange(method, path, payload)
        code = body.get("code") if isinstance(body, dict) else None
        ok = type(code) is int and code == 200
        self._report[stage + "Http"] = status
        self._report[stage + "Code200"] = ok
        require(status == 200 and ok, stage + "_response")
        return body

    def listed_model_sample(self, **params):
        require(not self._started, "no_repeat")
        self._started = True
        require(params == list_filter(self._vendor) and type(params["pageNum"]) is int
                and type(params["pageSize"]) is int, "unexpected_filter")
        page = self._read("list", "POST", PAGE, params)
        rows, total = page.get("data"), page.get("total")
        require(type(rows) is list and type(total) is int and total >= 0
                and len(rows) == min(total, params["pageSize"]), "invalid_paging")
        self._report["pageSizeObserved"] = len(rows)
        require(rows, "empty_page")
        require(all(type(r) is dict for r in rows), "malformed_row")
        first = rows[0]
        self._report.update(listIdType=id_type(first.get("id")),
                            listStrict=strict_id(first.get("id")),
                            allIdsStrict=all(strict_id(r.get("id")) for r in rows),
                            filters=all(r.get("cloudVendor") == self._vendor and
                                        r.get("status") == "LISTED" for r in rows))
        require(self._report["filters"], "filter_mismatch")
        require(all(type(first.get(k)) is str and first[k].strip() for k in FIELDS), "missing_field")
        require(first["capability"] in ("TEXT", "AUDIO", "IMAGE", "VIDEO"), "unknown_capability")
        segments = [path_segment(r.get("id")) for r in rows]
        require(len(set(segments)) == len(segments) and segments[0] not in self._used, "duplicate_id")
        self._report["canonicalUnique"] = True
        self._sample = segments[0], {k: first[k] for k in FIELDS}

    def same_model_detail(self):
        require(self._sample is not None, "missing_current_sample")
        segment, expected = self._sample
        self._sample = None
        require(segment not in self._used, "duplicate_id")
        self._used.add(segment)
        detail = self._read("detail", "GET", PREFIX + segment).get("data")
        require(type(detail) is dict, "invalid_detail")
        raw_id = detail.get("id")
        self._report.update(detailIdType=id_type(raw_id), detailStrict=strict_id(raw_id))
        matches = {k: detail.get(k) == expected[k] for k in FIELDS}
        matches["billingModePresent"] = (type(detail.get("billingMode")) is str
                                          and bool(detail["billingMode"].strip()))
        self._report["matches"] = matches
        matches["id"] = path_segment(raw_id) == segment
        require(all(matches.values()), "detail_mismatch")
        self._report["functional"] = "pass"
