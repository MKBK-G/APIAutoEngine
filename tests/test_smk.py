import os
import re
from pathlib import Path

import pytest
import yaml

from core.yaml_runner import load_case, run_case

ROOT = Path(__file__).parent / "testcases" / "smk"


@pytest.mark.parametrize("path", sorted(ROOT.glob("*/*.yaml")), ids=lambda p: p.stem)
def test_smk(kw, path):
    case = load_case(path)
    body = case["case"]
    number = body["name"].split()[0]
    if number in ("SMK-21-04", "SMK-21-08"):
        pytest.skip("按要求暂停调价")
    if os.getenv("TEC_READONLY") == "1" and not body.get("online_readonly"):
        if "manual_review" in body["steps"][0]:
            pytest.skip("保留人工场景")
        pytest.skip("不满足只读运行条件")
    if body.get("online_change"):
        if os.getenv("SMK_CHANGE") != number:
            pytest.skip("需单独指定 SMK_CHANGE 编号")
        if number == "SMK-09-01" and os.getenv("TEC_TEMP_CHAT_QUOTA") == "1":
            with kw.temporary_chat_quota():
                run_case(kw, case)
            return
        run_case(kw, case)
        return
    if body.get("online_readonly") and os.getenv("SMK_ONLINE") == "1":
        for step in body.get("setup", []):
            if "login_as" in step:
                role = step["login_as"]["role"]
                if not kw.ctx.get_var("accounts", {}).get(role):
                    pytest.skip(f"缺少本地账号 {role}")
        run_case(kw, case)
        return
    if "manual_review" in body["steps"][0]:
        run_case(kw, case)
        return

    source = os.getenv("SMK_DATA")
    if not source:
        pytest.skip("未指定 SMK_DATA 测试数据文件")
    data = yaml.safe_load(Path(source).read_text(encoding="utf-8-sig"))
    case_id = body["name"].split()[0]
    if case_id not in data:
        pytest.skip(f"未配置 {case_id}")
    inputs = data[case_id]
    assert isinstance(inputs, dict) and all(re.fullmatch(r"step\d+", k) for k in inputs)
    assert "<填写>" not in str(inputs), f"{case_id} 含未填写的模板字段"
    if "accounts" in data:
        kw.ctx.variables["accounts"] = {**kw.ctx.get_var("accounts", {}), **data["accounts"]}
    kw.ctx.variables.update(inputs)
    # 发出首个请求前检查整条链路，避免写入后才发现恢复参数缺失。
    required = set(re.findall(r"\$\{(step\d+\.[^}]+)\}", str(body)))
    missing = [key for key in sorted(required)
               if kw.ctx.resolve("${" + key + "}") == "${" + key + "}"]
    assert not missing, f"{case_id} 缺少参数 {missing}"
    run_case(kw, case)
