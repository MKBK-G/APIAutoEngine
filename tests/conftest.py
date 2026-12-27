import os

import pytest
import yaml

from core.context import TestContext
from keywords.library import KeywordLibrary

# 环境配置文件位置（相对本文件），统一从 config/config.yaml 读取
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "config.yaml")


def pytest_addoption(parser):
    # 注册 --env 命令行参数，用于切换运行环境，默认 vland
    parser.addoption("--env", action="store", default="vland", help="运行环境: vland")
    parser.addoption("--token-readonly", action="append", metavar="all|ID", default=None,
                     help="仅配合 --collect-only 收集受控项目，指定 all 或一个精确编号")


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
    config.setdefault("variables", {})["base_url"] = config.get("base_url", "")
    return config


@pytest.fixture
def ctx(env_config) -> TestContext:
    # 函数级：每个用例一份独立上下文，变量池互不影响
    return TestContext(env_config)


@pytest.fixture
def kw(ctx) -> KeywordLibrary:
    # 函数级：为每个用例创建关键字库，内部含独立的 HttpClient/Session
    return KeywordLibrary(ctx)
