import os
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from core.context import TestContext
from keywords.library import KeywordLibrary

# 环境配置文件位置（相对本文件），统一从 config/config.yaml 读取
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "config.yaml")


def pytest_addoption(parser):
    # 注册 --env 命令行参数，用于切换运行环境，默认 vland
    parser.addoption("--env", action="store", choices=["vland"], default="vland", help="运行环境: vland")


@pytest.fixture(scope="session")
def env_name(request) -> str:
    # 当前运行环境名（如 vland），由命令行 --env 指定
    return request.config.getoption("--env")


@pytest.fixture(scope="session")
def env_config(env_name) -> dict:
    # session 级：整个测试会话只加载一次配置文件
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    envs = cfg.get("environments", {})
    # 环境名未配置时直接报错，避免用例在错误的 base_url 上静默执行
    if env_name not in envs:
        raise RuntimeError(f"环境 '{env_name}' 未在 config.yaml 中配置")
    # 复制一份配置，防止用例修改污染 session 级原始数据
    config = dict(envs[env_name])
    # 把 base_url 同步进变量池，YAML 中可直接写 ${base_url}
    variables = config.setdefault("variables", {})
    variables["period_start"] = (date.today() - timedelta(days=7)).isoformat() + " 00:00:00"
    variables["period_end"] = (date.today() - timedelta(days=1)).isoformat() + " 23:59:59"
    variables["month"] = date.today().strftime("%Y-%m")
    variables["base_url"] = config["base_url"]
    variables["admin_url"] = config["admin_url"]
    assets = Path(CONFIG_PATH).resolve().parents[1] / "testdata"
    variables["license_path"] = str(assets / "license.png")
    variables["voucher_path"] = str(assets / "recharge.jpg")
    resources = Path(CONFIG_PATH).parent / "resources.local.yaml"
    if resources.is_file():
        variables.update(yaml.safe_load(resources.read_text(encoding="utf-8-sig")) or {})
    accounts = variables.setdefault("accounts", {})
    accounts["ops_admin"] = dict(username=variables["admin_username"], password=variables["admin_password"])
    local = Path(CONFIG_PATH).parent / config["accounts_file"]
    if local.is_file():
        accounts.update(yaml.safe_load(local.read_text(encoding="utf-8-sig")) or {})
    variables["admin_username"] = accounts["ops_admin"]["username"]
    variables["admin_password"] = accounts["ops_admin"]["password"]
    username = os.getenv("VLAND_COMPANY_USERNAME")
    password = os.getenv("VLAND_COMPANY_PASSWORD")
    if username and password:
        accounts["company_admin"] = dict(username=username, password=password)
    return config


@pytest.fixture
def ctx(env_config) -> TestContext:
    # 函数级：每个用例一份独立上下文，变量池互不影响
    return TestContext(env_config)


@pytest.fixture
def kw(ctx) -> KeywordLibrary:
    # 函数级：为每个用例创建关键字库，内部含独立的 HttpClient/Session
    library = KeywordLibrary(ctx)
    if os.getenv("TEC_READONLY") == "1":
        from tests.tec_readonly import restrict_client
        restrict_client(library.client)
    return library
