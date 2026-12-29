"""使用环境中已有账号，只登录和查询，不写入业务数据。"""
import os

import pytest

from core.yaml_runner import run_case


pytestmark = pytest.mark.skipif(os.getenv("SMK_ONLINE") != "1", reason="设置 SMK_ONLINE=1 启用在线查询")


def test_online_business(kw):
    run_case(kw, {"steps": [{"login_as": {"role": "ops_admin"}}]})
    result = kw._business("/ops/company/page", {"pageNum": 1, "pageSize": 1}, method="GET")
    assert result["data"], "没有可供核对的企业"
    company = result["data"][0]
    run_case(kw, {"steps": [{"ensure_company": {"name": company["companyName"]}}]})
    assert kw.ctx.get_var("company_id") == int(company["id"])


def test_online_company(kw):
    kw.require_company_account()
    kw.login_as("company_admin")
    kw.ensure_balance(0)
    models = kw.fetch_chat_models()
    assert models, "当前企业没有可用的对话模型"
    kw.ensure_model_access(models[0]["modelCode"])


def test_online_government(kw):
    if not kw.ctx.get_var("accounts").get("government_admin"):
        pytest.skip("缺少政府端账号")
    kw.login_as("government_admin")
    data = kw._business("/government/account/current-primary", method="GET")["data"]
    assert data
