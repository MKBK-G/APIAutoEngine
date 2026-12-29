import os

import pytest

from core.yaml_runner import load_case, run_case, discover_cases

# 用例目录：目录下每个 yaml/yml 文件都会被当作一条独立用例
CASE_DIR = os.path.join(os.path.dirname(__file__), "testcases")
# 收集阶段即扫描目录，文件列表固定，执行过程中新增用例不会被动态纳入
CASE_FILES = discover_cases(CASE_DIR)


@pytest.mark.parametrize(
    "case_file",
    CASE_FILES,
    # 用例 ID 取文件名（不含扩展名），便于 pytest -k 按名称过滤
    ids=[os.path.splitext(os.path.basename(f))[0] for f in CASE_FILES],
)
def test_yaml_case(kw, case_file):
    # 读取 YAML -> 交由 Engine 按 steps 顺序执行，断言失败即抛出异常导致用例失败
    if os.getenv("TEC_READONLY") == "1" and os.path.basename(case_file) != "login.yaml":
        pytest.skip("只读运行排除模型消费及入驻审批")
    case = load_case(case_file)
    run_case(kw, case)