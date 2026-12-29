"""隔离的通知和账号流程。所有请求经内存服务处理，不连接 TEC。"""
from pathlib import Path
from secrets import randbelow, token_hex
from unittest.mock import Mock
from uuid import uuid4
from urllib.parse import urlsplit

import pytest

from core.context import TestContext as Context
from core.yaml_runner import load_case, run_case
from keywords.library import KeywordLibrary

ROOT = Path(__file__).parent / "testcases"


def response(data=None, code=200, **extra):
    result = Mock(status_code=200, content=b"{}")
    result.json.return_value = dict(data=data, code=code, **extra)
    return result


class AccountService:
    def __init__(self):
        self.phone = f"199{randbelow(10**8):08d}"
        self.email = token_hex(5) + "@example.invalid"
        self.sms_recipient = self.phone
        self.sms = {self.sms_recipient: self.otp()}
        self.inbox = {}
        self.application = None
        self.password = None
        self.session = None

    @staticmethod
    def otp():
        return f"{randbelow(10**6):06d}"

    def request(self, method, url, **kwargs):
        path = urlsplit(url).path
        body = kwargs.get("json") or {}
        auth = (kwargs.get("headers") or {}).get("Authorization")
        if path == "/admin-api/login":
            if body["username"] == "operator" and body["password"] == "fixture":
                return response(token="operator-token")
            if (not self.password or body["username"] != self.phone
                    or body["password"] != self.password):
                return response(code=1001101)
            self.session = token_hex(12)
            return response(token=self.session)
        if path.startswith("/admin-api/ops/") or path == "/admin-api/common/upload":
            assert auth == "Bearer operator-token"
        if path == "/admin-api/common/upload":
            assert kwargs["files"]["file"][1].read()
            return response(url="https://mock.invalid/license.png")
        if path == "/admin-api/potral/home/company":
            assert body["businessLicense"] == "https://mock.invalid/license.png"
            assert body["contactEmail"] == self.email
            assert len(body["unifiedSocialCreditCode"]) == 18
            if not body["smsCode"] or self.sms.get(self.sms_recipient) != body["smsCode"]:
                return response(code=400)
            assert body["contactPhone"] != self.sms_recipient
            del self.sms[self.sms_recipient]
            self.application = dict(body, id=123, auditStatus="PENDING_REVIEW")
            return response(123)
        if path == "/admin-api/ops/companyEntryApply/page":
            assert all(body[k] == self.application[k] for k in ("companyName", "auditStatus"))
            return response([self.application], total=1)
        if path == "/admin-api/ops/companyEntryApply/audit":
            assert body["id"] == self.application["id"] and body["passed"]
            assert self.application["auditStatus"] == "PENDING_REVIEW"
            self.application.update(auditStatus="APPROVED", applicationNo="MOCK123")
            self.password = token_hex(12)
            self.inbox[self.email] = self.password
            return response(1)
        if path == "/admin-api/portal/home/company/progress":
            assert kwargs["params"]["keyword"] == self.phone
            return response(self.application)
        if path == "/admin-api/enterprise/employee/current":
            if not self.session or auth != "Bearer " + self.session:
                return response(code=401)
            return response(dict(role="ENTERPRISE_ADMIN", phone=self.phone))
        if path == "/admin-api/portal/home/password/forgot/send-code":
            assert body["email"] == self.email
            self.inbox[self.email] = self.otp()
            return response()
        if path == "/admin-api/portal/home/password/reset":
            if not body["code"] or self.inbox.get(body["email"]) != body["code"]:
                return response(code=400)
            assert body["newPassword"] == body["confirmPassword"]
            self.inbox.pop(body["email"])
            self.password = body["newPassword"]
            self.session = None
            return response()
        raise AssertionError(f"未配置模拟接口 {method} {path}")


@pytest.fixture
def workflow(tmp_path):
    service = AccountService()
    license_file = tmp_path / "fixture.png"
    license_file.write_bytes(b"offline fixture")
    variables = dict(base_url="https://mock.invalid", mobile=service.phone, verification_mobile=service.sms_recipient, email=service.email,
                     mail_destination="fixture@gmail.com", sms_code=service.sms[service.phone], license_path=str(license_file),
                     accounts={"ops_admin": dict(username="operator", password="fixture")})
    kw = KeywordLibrary(Context(dict(base_url=variables["base_url"], variables=variables)))
    def dispatch(method, url, **kwargs):
        if not service.application and service.phone != kw.ctx.get_var("mobile"):
            service.phone = kw.ctx.get_var("mobile")
            service.email = kw.ctx.get_var("email")
        return service.request(method, url, **kwargs)
    kw.client.request = dispatch
    return service, kw


def onboard(service, kw):
    case = load_case(ROOT / "company_onboarding.yaml")["case"]
    # 模拟收件箱中的初始密码只在审批通过后产生。
    setup = [item for item in case["setup"] if item != "require_onboarding_password"]
    steps = case["steps"]
    split = next(i for i, item in enumerate(steps) if isinstance(item, dict) and item.get("send_post", {}).get("url", "").endswith("/login"))
    run_case(kw, dict(setup=setup, steps=steps[:split]))
    kw.ctx.variables["initial_password"] = service.inbox.pop(service.email)
    run_case(kw, dict(steps=steps[split:]))
    assert not service.sms and not service.inbox
    assert kw.ctx.get_var("company_token") == service.session


def test_invalid_sms_blocks_approval(workflow):
    service, kw = workflow
    kw.ctx.variables["sms_code"] = "invalid"
    with pytest.raises(AssertionError, match="JSONPath"):
        onboard(service, kw)
    assert service.application is None and service.password is None


def test_onboarding_and_reset(workflow):
    service, kw = workflow
    onboard(service, kw)
    original = service.password
    folder = ROOT / "smk" / "authentication"
    kw.ctx.variables["step1"] = {"body": {"email": service.email}}
    run_case(kw, load_case(next(folder.glob("*verification_code.yaml"))))
    assert service.inbox[service.email] and original == service.password
    old_login = dict(username=service.phone, password=original, code="")
    kw.send_post("/admin-api/login", json=old_login)
    previous = kw.ctx.last_response.json()["token"]
    reset = load_case(next(folder.glob("*password_reset.yaml")))["case"]["steps"]
    split = next(i for i, step in enumerate(reset) if step.get("send_post", {}).get("url", "").endswith("/reset"))
    run_case(kw, dict(steps=reset[:split]))
    password = token_hex(12)
    body = dict(email=service.email, code=service.inbox[service.email],
                newPassword=password, confirmPassword=password)
    kw.ctx.variables.update(step2={"body": body, "headers": {"Idempotency-Key": str(uuid4())}},
                            step3=dict(old_login, status=200, error_code=1001101),
                            step4=dict(old_login, password=password))
    run_case(kw, dict(steps=reset[split:]))
    assert not service.inbox and kw.ctx.get_var("token") == service.session
    kw.send_get("/admin-api/enterprise/employee/current", headers={"Authorization": "Bearer " + previous})
    kw.assert_access_denied(401)
    kw.send_post("/admin-api/portal/home/password/reset", json=body)
    kw.assert_jsonpath("$.code", 400)
