import os

import pytest
import yaml

from core.context import TestContext
from keywords.library import KeywordLibrary

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "config.yaml")


def pytest_addoption(parser):
    parser.addoption("--env", action="store", default="vland", help="运行环境: vland")


@pytest.fixture(scope="session")
def env_name(request) -> str:
    return request.config.getoption("--env")


@pytest.fixture(scope="session")
def env_config(env_name) -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    envs = cfg.get("environments", {})
    if env_name not in envs:
        raise RuntimeError(f"环境 '{env_name}' 未在 config.yaml 中配置")
    config = dict(envs[env_name])
    config.setdefault("variables", {})["base_url"] = config.get("base_url", "")
    return config


@pytest.fixture
def ctx(env_config) -> TestContext:
    return TestContext(env_config)


@pytest.fixture
def kw(ctx) -> KeywordLibrary:
    return KeywordLibrary(ctx)