from typing import Any, Dict, List

from core.logger import logger


class Engine:
    """按步骤顺序执行关键字。支持 YAML 用例与代码式用例共用同一调度。

    步骤（step）支持三种写法：
      - 字符串：无参关键字，如 "assert_status"（极少用）
      - 单键字典：{关键字名: 参数}，参数可以是标量、dict（按关键字名传参）、或 list
      - 关键字名即 KeywordLibrary 上的方法名，通过反射调用
    """

    def __init__(self, keyword_library):
        # keyword_library 通常是 KeywordLibrary 实例，持有 ctx 与 http client
        self.kw = keyword_library

    def run(self, steps: List[Any]) -> None:
        # 按顺序串行执行，任一步抛异常则整个用例中断
        for i, step in enumerate(steps, start=1):
            self._exec(i, step)

    def _exec(self, index: int, step: Any) -> None:
        # 字符串形式：视作无参关键字调用
        if isinstance(step, str):
            self._invoke(step, None)
            return

        if not isinstance(step, dict):
            raise TypeError(f"第 {index} 步格式错误，应为 str 或 dict，实际: {type(step)}")

        # 字典形式：每个键值对视为一次关键字调用（通常只有一个键）
        for name, params in step.items():
            self._invoke(name, params)

    def _invoke(self, name: str, params: Any) -> None:
        # 通过反射在关键字库上查找同名方法，找不到即视为 YAML 写错关键字
        method = getattr(self.kw, name, None)
        if method is None or not callable(method):
            raise RuntimeError(f"未定义关键字: {name}")

        # 先做变量替换，把 ${var} 解析成实际值，再决定传参方式
        params = self.kw.ctx.resolve(params)
        logger.info(f"step -> {name}")
        if params is None:
            # 无参关键字
            method()
        elif isinstance(params, dict):
            # 字典参数按关键字签名展开为关键字实参（method(**params)）
            method(**params)
        else:
            # 标量或 list 作为唯一位置参数传入
            method(params)