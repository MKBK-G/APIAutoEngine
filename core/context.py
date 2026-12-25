import re
from typing import Any, Dict

from core.logger import logger

# 匹配 ${变量名} 占位符，变量名中允许有空格，解析时会 strip
_VAR_PATTERN = re.compile(r"\$\{([^}]+)\}")

# 变量查找失败的哨兵对象：用于区分「取到了 None」与「路径根本不存在」
_MISSING = object()


class TestContext:
    """用例运行时上下文：变量池 + 最近一次响应 + 环境配置。

    生命周期跟随 pytest 的 ctx fixture（函数级），即每个用例拿到一份全新上下文，
    用例之间不共享变量，避免互相污染。
    """

    def __init__(self, env_config: Dict[str, Any]):
        # 保存环境原始配置（base_url、timeout、headers 等），供 KeywordLibrary 初始化使用
        self.env_config = env_config
        # 变量池：以环境配置中的 variables 为初始值，用例执行中可继续追加
        self.variables: Dict[str, Any] = dict(env_config.get("variables", {}))
        # 最近一次 HTTP 响应，断言类关键字全部基于它取值
        self.last_response = None
        # 最近一次 SSE（text/event-stream）原始文本，供流式对话相关关键字解析帧
        self.last_sse = None

    def set_var(self, name: str, value: Any) -> None:
        # 写入/覆盖变量池，例如 extract 关键字提取 token 后调用
        self.variables[name] = value
        logger.info(f"set_var  {name} = {value!r}")

    def get_var(self, name: str, default: Any = None) -> Any:
        return self.variables.get(name, default)

    def log(self, message: str) -> None:
        logger.info(str(message))

    def resolve(self, value: Any) -> Any:
        """递归解析 ${var} 占位符。

        整条字符串恰好是一个 ${var} 时返回原始类型值（int/bool/list 不会被字符串化）；
        否则进行字符串内联替换。
        """
        # 按类型递归：dict / list 逐层下钻，标量原样返回
        if isinstance(value, str):
            return self._resolve_str(value)
        if isinstance(value, dict):
            return {k: self.resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.resolve(v) for v in value]
        return value

    def _lookup(self, name: str) -> Any:
        """按变量名取值，支持点分隔路径，如 ${model.modelCode}、${list.0.id}。

        遍历模型列表时无法把整个模型对象塞进单个键名，故需按路径逐层下钻；
        任一层不存在则返回 _MISSING，由调用方决定回退行为。
        """
        parts = [p for p in name.split(".") if p]
        if not parts or parts[0] not in self.variables:
            return _MISSING
        cur = self.variables[parts[0]]
        for p in parts[1:]:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            elif isinstance(cur, list) and p.isdigit() and 0 <= int(p) < len(cur):
                cur = cur[int(p)]
            else:
                return _MISSING
        return cur

    def _resolve_str(self, s: str) -> Any:
        # 整串就是 ${var} 时保留原始类型（如 int/bool/list），不做字符串化
        full = _VAR_PATTERN.fullmatch(s.strip())
        if full:
            value = self._lookup(full.group(1).strip())
            if value is not _MISSING:
                return value

        # 否则做内联替换：${a} 与固定文本混排的场景，结果必然是字符串
        def repl(m: re.Match) -> str:
            value = self._lookup(m.group(1).strip())
            if value is not _MISSING:
                return str(value)
            # 变量不存在时保持原样，便于在报错信息中定位未定义的变量
            return m.group(0)

        return _VAR_PATTERN.sub(repl, s)
