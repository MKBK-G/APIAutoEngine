import os

import pytest

from keywords.reversible import temporary_value


@pytest.mark.parametrize("fail", [False, True])
def test_restore_on_exit(fail):
    values = [0]
    def execute():
        with temporary_value(lambda: values[-1], values.append, 0, 1):
            if fail:
                raise ValueError("simulated")
    if fail:
        with pytest.raises(ValueError):
            execute()
    else:
        execute()
    assert values == [0, 1, 0]


def test_snapshot_mismatch():
    values = [2]
    with pytest.raises(AssertionError):
        with temporary_value(lambda: values[-1], values.append, 0, 1):
            pytest.fail("unexpected write")
    assert values == [2]


@pytest.mark.parametrize("number,keyword,params", [
    ("11-03", "check_employee_toggle", {}),
    ("12-01", "check_department_lifecycle", {}),
    ("13-01", "check_quota", {"scope": "employee"}),
    ("13-02", "check_quota", {"scope": "dept"}),
    ("14-03", "check_key_status", {}),
    ("20-03", "verify_company_toggle", {}),
    ("21-03", "verify_model_scope", {}),
    ("21-07", "verify_model_scope", {"api": True}),
    ("22-01", "verify_limit_roundtrip", {}),
])
def test_tec_component(kw, number, keyword, params):
    if os.getenv("TEC_READONLY") == "1" or os.getenv("TEC_COMPONENT") != number:
        pytest.skip("需要明确指定单项 TEC 变更检查")
    getattr(kw, keyword)(**params)


@pytest.mark.parametrize("action", ["add", "reset/1", "delete/1", "status"])
def test_tec_restrict_key_mutations(action, monkeypatch):
    from core.http_client import HttpClient
    client = HttpClient("https://tec.vlanddigital.com/model-hub-api")
    monkeypatch.setattr(client.session, "request", lambda *a, **kw: pytest.fail("network"))
    with pytest.raises(ValueError):
        client.request("POST", "/admin-api/enterprise/open-api-key/" + action, json={"status": "RESET"})


@pytest.mark.parametrize("shared", [True, False])
def test_chat_quota_rollback(kw, monkeypatch, shared):
    monkeypatch.setattr(kw, "_test_employee", lambda: dict(id=1, deptId=2))
    limits = {"dept": 40, "employee": 10}
    writes = []

    def business(path, payload=None, **kwargs):
        if "/detail/" in path:
            kind = path.split("/")[-3]
            return dict(data=dict(id=1, deptId=2, memberCount=2 if shared else 1,
                                  assignedPointsQuotaUnlimited=limits[kind] is None,
                                  assignedPointsQuota=limits[kind]))
        kind = path.split("/")[-2]
        writes.append(kind)
        limits[kind] = payload["assignedPointsQuota"]

    monkeypatch.setattr(kw, "_business", business)
    if shared:
        with pytest.raises(AssertionError):
            with kw.temporary_chat_quota():
                pytest.fail("shared department")
        assert not writes
    else:
        with pytest.raises(RuntimeError, match="chat failed"):
            with kw.temporary_chat_quota():
                assert limits == {"dept": None, "employee": None}
                raise RuntimeError("chat failed")
        assert writes == ["dept", "employee", "employee", "dept"]
    assert limits == {"dept": 40, "employee": 10}
