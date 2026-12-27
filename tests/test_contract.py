"""In-memory schema fixtures to isolate JSONPath, identity type and linkage issues."""
import logging
from types import SimpleNamespace

import pytest
from core.context import TestContext as Context
from core.yaml_runner import load_case, run_case
from keywords.assertions import AssertKeywords
from keywords.variables import VariableKeywords
from core.cases import ROOT, FILES, load_checked
from core.live import check_link, model_id_evidence
from core.scenes import evaluate


class Offline(AssertKeywords, VariableKeywords):
    def __init__(self, body):
        self.ctx = Context({"variables": {"month": "2001-01"}})
        self.ctx.last_response = SimpleNamespace(status_code=200, json=lambda: body)


def validate(case, data):
    body = {"code": 200, "data": data, "total": 1}
    spec = load_case(str(ROOT / "运营端" / ("API-" + case + ".yaml")))
    kw = Offline(body)
    for step in spec["case"]["steps"][1:]:
        run_case(kw, {"steps": [step]})
        field = step.get("extract", {}).get("name")
        if field and field != "observed":
            check_link(field, kw.ctx.get_var(field))


@pytest.mark.parametrize("case,good,change", [
    ("01-O", [{"companyId": 3}], {"companyId": "3"}),
    ("02-O", [{"rechargeRecordId": "R", "companyId": 3, "submissionSequence": 1,
                "rechargeAmount": 1, "convertedPoints": 2}], {"submissionSequence": None}),
    *(("00-O-" + code, [{"id": 5, "modelCode": "sample", "capability": "TEXT"}],
       {"id": "5"}) for code in ("TX", "ALI", "VOL", "DX")),
    *(("RV-O-" + code, {"cloudVendor": vendor, "billMonth": "2001-01", "platform": 1},
       {"platform": "1"}) for code, vendor in (("TX", "TENCENT_CLOUD"), ("ALI", "ALIYUN"))),
])
def test_synthetic_only(case, good, change):
    # No HTTP client. The deliberately altered example is not a live response.
    prior = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        validate(case, good)
        (good[0] if isinstance(good, list) else good).update(change)
        with pytest.raises(AssertionError):
            validate(case, good)
    finally:
        logging.disable(prior)


@pytest.mark.parametrize("value,eligible", [
    (7, True), ("7", True), (2**63, False), (0, False), ("1/2", False),
    ("01", False), (True, False), (None, False), (1.5, False),
])
def test_path_does_not_override_wire_contract(value, eligible):
    assert model_id_evidence(value)["positiveInt64Path"] is eligible
    if type(value) is int and eligible:
        check_link("model_TX", value)
    else:
        with pytest.raises(AssertionError):
            check_link("model_TX", value)


def test_synthetic_scenario_boundaries():
    path = ROOT / "回归场景" / "API-R-01-SIZE.yaml"
    data = [{"auditStatus": "PENDING_REVIEW"}]
    obj = SimpleNamespace(status_code=200, json=lambda: {"code": 200, "total": 1, "data": data})
    sources = {"API-01-O-PENDING": obj}
    assert evaluate(path, sources) == "blocked"
    assert evaluate(path, sources, aligned=True) == "fragment-pass"
    data.append(data[0])
    assert evaluate(path, sources, aligned=True) == "fragment-fail"


def test_synthetic_scenario_link():
    path = ROOT / "冒烟场景" / "SMK-18.yaml"
    rows = [{"rechargeRecordId": "A", "companyId": 1, "status": "REJECTED"}]
    left = SimpleNamespace(status_code=200, json=lambda: {"code": 200, "data": rows})
    right = SimpleNamespace(status_code=200, json=lambda: {"code": 200, "data": [dict(rows[0])]})
    sources = {"API-02-O-REJECT": left}
    assert evaluate(path, sources, aligned=True) == "blocked"
    sources["API-02-E-REJECT"] = right
    assert evaluate(path, sources, aligned=True) == "fragment-pass"
    right.json = lambda: {"code": 200, "data": [dict(rows[0], companyId=2)]}
    assert evaluate(path, sources, aligned=True) == "fragment-fail"


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_offline_contract(path):
    """Collect and bind the native keyword calls, without sending requests."""
    load_checked(path)
