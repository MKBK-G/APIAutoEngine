import re
from typing import Any, Dict

from core.logger import logger

_VAR_PATTERN = re.compile(r"\$\{([^}]+)\}")


class TestContext:
    """用例运行时上下文：变量池 + 最近一次响应 + 环境配置。"""

    def __init__(self, env_config: Dict[str, Any]):
        self.env_config = env_config
        self.variables: Dict[str, Any] = dict(env_config.get("variables", {}))
        self.last_response = None

    def set_var(self, name: str, value: Any) -> None:
        self.variables[name] = value
        logger.info(f"set_var  {name} = {value!r}")

    def get_var(self, name: str, default: Any = None) -> Any:
        return self.variables.get(name, default)

    def log(self, message: str) -> None:
        logger.info(str(message))

    def resolve(self, value: Any) -> Any:
        """递归解析 ${var} 占位符。

        整条字符串恰好是一个 ${var} 时返回原始类型值；
        否则进行字符串内联替换。
        """
        if isinstance(value, str):
            return self._resolve_str(value)
        if isinstance(value, dict):
            return {k: self.resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.resolve(v) for v in value]
        return value

    def _resolve_str(self, s: str) -> Any:
        full = _VAR_PATTERN.fullmatch(s.strip())
        if full:
            name = full.group(1).strip()
            if name in self.variables:
                return self.variables[name]

        def repl(m: re.Match) -> str:
            n = m.group(1).strip()
            if n in self.variables:
                return str(self.variables[n])
            return m.group(0)

        return _VAR_PATTERN.sub(repl, s)