import os
from typing import Any, Dict

import yaml

from core.engine import Engine


def load_case(path: str) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_case(kw, case: Dict[str, Any]) -> None:
    case_body = case.get("case", case)
    if "name" in case_body:
        from core.logger import logger
        logger.info(f"=== 用例: {case_body['name']} ===")
    steps = case_body.get("steps", [])
    Engine(kw).run(steps)


def discover_cases(case_dir: str) -> list:
    files = []
    for name in sorted(os.listdir(case_dir)):
        if name.endswith((".yaml", ".yml")):
            files.append(os.path.join(case_dir, name))
    return files