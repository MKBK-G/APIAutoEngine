from pathlib import Path
from unittest.mock import Mock

import pytest

from core.yaml_runner import load_case, run_case


@pytest.fixture
def business(kw, monkeypatch):
    kw.ctx.variables["accounts"] = {
        role: {"username": role, "password": "mock"}
        for role in ("company_admin", "company_employee", "ops_admin")
    }
    monkeypatch.setattr(kw.client, "request", Mock())
    return kw


def reply(data=None, code=200, **fields):
    response = Mock(status_code=200, content=b"{}")
    response.json.return_value = dict(code=code, data=data, **fields)
    return response


@pytest.mark.parametrize("reject", [True, False])
def test_employee_case_restores_status(business, reject):
    kw = business
    kw.ctx.variables["step2"] = {"status": 200, "error_code": 403}
    employee = dict(id=7, role="EMPLOYEE", status="NORMAL")
    login = reply(token="employee")
    kw.client.request.side_effect = [
        login, reply(employee), reply(token="admin"), reply(employee),
        reply(1), reply(dict(employee, status="DISABLED")),
        reply(code=403) if reject else login,
        reply(1), reply(employee), login, reply(employee),
    ]
    case = load_case(next(Path(__file__).parent.glob("testcases/smk/organization/*toggle_employee.yaml")))
    if reject:
        run_case(kw, case)
    else:
        with pytest.raises(AssertionError, match="JSONPath"):
            run_case(kw, case)
    writes = [c.kwargs for c in kw.client.request.call_args_list if c.args[1].endswith("/status")]
    assert [c["json"] for c in writes] == [
        {"ids": [7], "status": "DISABLED"}, {"ids": [7], "status": "NORMAL"}]
    assert all(c["headers"]["Authorization"] == "Bearer admin" for c in writes)


def test_cleanup_only_new_resources(business):
    kw = business
    kw.ctx.variables["token"] = "admin"
    kw.client.request.side_effect = [
        reply([{"deptName": "existing", "deptId": 1}]),
        reply([]), reply(2), reply([], total=0), reply({"id": 3}), reply(1), reply(1),
    ]
    kw.ensure_department("existing", create=True)
    kw.ensure_department("new", create=True)
    kw.ensure_api_key(4, "test", create=True, model_ids=[1])
    kw.cleanup_created_resources()
    kw.cleanup_created_resources()
    deletes = [c.args[1] for c in kw.client.request.call_args_list if "/delete/" in c.args[1]]
    assert deletes == ["/admin-api/enterprise/open-api-key/delete/3",
                       "/admin-api/enterprise/dept/delete/2"]


def test_setup_failure_runs_all_cleanup(business):
    kw = business
    kw.ctx.variables["token"] = "admin"
    kw.client.request.side_effect = [reply({"pointsBalance": 0})]
    with pytest.raises(AssertionError, match="积分不足"):
        run_case(kw, {"setup": [{"ensure_balance": {"minimum": 1}}],
                      "steps": ["unexpected"],
                      "teardown": ["unknown", {"set_var": {"name": "clean", "value": True}}]})
    assert kw.ctx.get_var("clean") is True
    assert kw.client.request.call_count == 1


def test_employee_lookup_uses_record_id(business):
    kw = business
    kw.ctx.variables["token"] = "admin"
    kw.client.request.side_effect = [
        reply([], total=0), reply("ok"),
        reply([dict(id=2, userId=3, role="EMPLOYEE", email="test@example.org", deptId=1)], total=1)]
    kw.ensure_employee("test@example.org", 1, create_body={"name": "test"})
    assert kw.ctx.get_var("employee_id") == 2
    assert kw.ctx.get_var("employee_user_id") == 3


def test_account_required_before_request(business):
    with pytest.raises(ValueError, match="accounts"):
        business.login_as("missing")
    business.client.request.assert_not_called()


@pytest.mark.parametrize("same_order", [True, False])
def test_pending_recharge(business, same_order):
    kw = business
    kw.ctx.variables["step1"] = {"body": {"rechargeAmount": 100, "transferVoucher": "mock"}}
    balance = reply({"pointsBalance": 10})
    company = dict(id=12, rechargeRecordId="R12", companyId=3, status="PENDING_CHECK")
    ops = dict(company, rechargeRecordId="R12" if same_order else "R13")
    kw.client.request.side_effect = [
        reply(token="ops"), reply(token="admin"), balance, reply(12), balance,
        reply([company], total=1), reply(token="ops"), reply([ops])]
    case = load_case(next(Path(__file__).parent.glob("testcases/smk/recharge/*request_recharge.yaml")))
    if same_order:
        run_case(kw, case)
    else:
        with pytest.raises(AssertionError, match="运营端"):
            run_case(kw, case)


def test_model_preparation(business):
    kw = business
    kw.client.request.side_effect = [reply(token="employee"), reply([{"modelId": 2, "modelCode": "demo"}])]
    kw.login_as("company_employee")
    kw.ensure_model_access("demo")
    assert kw.ctx.get_var("model_id") == 2
    assert kw.client.request.call_args.kwargs["headers"]["Authorization"] == "Bearer employee"


def test_company_string_id(business):
    business.ctx.variables["token"] = "admin"
    business.client.request.return_value = reply(
        [{"companyName": "example", "id": "1234567890123456789"}], total=1)
    business.ensure_company("example")
    assert business.ctx.get_var("company_id") == 1234567890123456789


def test_generation_budget(business):
    business.client.request.return_value = reply()
    for path in ("chat/completions", "gen/image/generate", "gen/video/submit"):
        business.send_post("/admin-api/enterprise/" + path)
    with pytest.raises(AssertionError, match="最多生成三次"):
        business.send_post(business.client.base_url + "/admin-api/enterprise/chat/completions")
    assert business.client.request.call_count == 3


def test_mock_contacts(business):
    business.ctx.variables["mail_destination"] = "fixture@gmail.com"
    business.prepare_test_contacts()
    assert business.ctx.get_var("email").startswith("fixture+")
    assert business.ctx.get_var("email").endswith("@gmail.com")
    assert len(business.ctx.get_var("mobile")) == 11
    business.client.request.assert_not_called()


@pytest.mark.parametrize("number", ["17_01", "18_01", "18_02"])
def test_recharge_transitions(business, number):
    pending = "PENDING_CHECK"
    state = dict(id=7, rechargeRecordId="R7", status=pending, rechargeAmount=100)
    credits = []
    history = [100]
    detail = dict(query=dict(rechargeRecordId="R7"), path="$.data.status", expected=pending)
    approve = dict(body=dict(id=7, status="APPROVED", remark="ok"))
    reject = dict(body=dict(id=7, status="REJECTED", remark=""))
    denied = dict(status=200, error_code=409)
    page = dict(pageNum=1, pageSize=10, companyId=3)
    if number == "17_01":
        steps = [detail, approve, dict(approve, **denied),
                 dict(query=dict(page, companyName="", status="APPROVED"),
                      path="$.data[0].status", expected="APPROVED"),
                 dict(query=dict(page, memberName="", modelType="", deptId="", capability="",
                                 beginTime="", endTime=""), path="$.data", expected=[])]
    elif number == "18_01":
        steps = [dict(reject, **denied), detail]
    else:
        reject["body"]["remark"] = "replace"
        steps = [reject, dict(body=dict(id=7, transferVoucher="replacement", rechargeAmount=80)),
                 dict(path="$.data[0].rechargeRecordId", expected="R7")]
    for index, step in enumerate(steps, 1):
        business.ctx.variables[f"step{index}"] = dict(step, token="mock")

    def request(method, url, json=None, params=None, **kwargs):
        if url.endswith("/detail"):
            assert params["rechargeRecordId"] == state["rechargeRecordId"]
            return reply(state.copy())
        if url.endswith("/check"):
            assert method == "POST" and json["id"] == state["id"]
            if state["status"] != pending or not json["remark"].strip():
                return reply(code=409)
            state["status"] = json["status"]
            if state["status"] == "APPROVED":
                credits.append(state["rechargeAmount"] * 10)
            return reply(1)
        if url.endswith("/reuploadVoucher"):
            assert state["status"] == "REJECTED" and json["id"] == state["id"]
            assert json["transferVoucher"] == "replacement"
            state.update(json, status=pending)
            history.append(state["rechargeAmount"])
            return reply(1)
        if url.endswith("/consumption/page"):
            return reply([])  # Consumption records are not credit entries.
        if url.endswith("/listPending"):
            assert state["status"] == pending
        else:
            assert url.endswith("/recharge/page") and params["status"] == state["status"]
        return reply([state.copy()])

    business.client.request.side_effect = request
    case = next(Path(__file__).parent.glob(f"testcases/smk/recharge/smk_{number}_*.yaml"))
    run_case(business, load_case(case))
    assert history == ([100, 80] if number == "18_02" else [100])
    assert credits == ([1000] if number == "17_01" else [])
    assert state["status"] == ("APPROVED" if number == "17_01" else pending)
