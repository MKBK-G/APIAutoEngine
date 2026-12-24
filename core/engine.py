from typing import Any, Dict, List

from core.logger import logger


class Engine:
    """按步骤顺序执行关键字。支持 YAML 用例与代码式用例共用同一调度。"""

    def __init__(self, keyword_library):
        self.kw = keyword_library

    def run(self, steps: List[Any]) -> None:
        for i, step in enumerate(steps, start=1):
            self._exec(i, step)

    def _exec(self, index: int, step: Any) -> None:
        if isinstance(step, str):
            self._invoke(step, None)
            return

        if not isinstance(step, dict):
            raise TypeError(f"第 {index} 步格式错误，应为 str 或 dict，实际: {type(step)}")

        for name, params in step.items():
            self._invoke(name, params)

    def _invoke(self, name: str, params: Any) -> None:
        method = getattr(self.kw, name, None)
        if method is None or not callable(method):
            raise RuntimeError(f"未定义关键字: {name}")

        params = self.kw.ctx.resolve(params)
        logger.info(f"step -> {name}")
        if params is None:
            method()
        elif isinstance(params, dict):
            method(**params)
        else:
            method(params)