import os
from typing import Any, Dict

import yaml

from core.engine import Engine


def load_case(path: str) -> Dict[str, Any]:
    """读取单个 YAML 用例文件为字典（utf-8 保证中文用例名/描述正常解析）。"""
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_case(kw, case: Dict[str, Any]) -> None:
    """执行一个已加载的用例字典。

    兼容两种顶层结构：标准写法 {case: {name, steps}}；
    以及省略 case 包裹、直接 {name, steps} 的简写。
    """
    # 优先取 case 节点，没有则整体视作用例体
    case_body = case.get("case", case)
    if "name" in case_body:
        # 延迟导入 logger，避免模块级循环依赖
        from core.logger import logger
        logger.info(f"=== 用例: {case_body['name']} ===")
    engine = Engine(kw)
    failure = None
    try:
        engine.run(case_body.get("setup", []))
        engine.run(case_body.get("steps", []))
    except BaseException as exc:
        failure = exc
        raise
    finally:
        errors = []
        for step in case_body.get("teardown", []):
            try:
                engine.run([step])
            except Exception as exc:
                errors.append(exc)
        if errors:
            if failure is None:
                raise errors[0]
            from core.logger import logger
            for error in errors:
                logger.error("用例失败后清理也失败: %s", error)


def discover_cases(case_dir: str) -> list:
    """扫描用例目录，返回按文件名排序的 YAML 文件绝对路径列表。

    排序保证执行顺序稳定、报告中的用例 ID 顺序可预期。
    """
    files = []
    for name in sorted(os.listdir(case_dir)):
        # 同时兼容 .yaml 与 .yml 两种扩展名
        if name.endswith((".yaml", ".yml")):
            files.append(os.path.join(case_dir, name))
    return files
