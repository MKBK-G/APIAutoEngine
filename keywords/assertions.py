from jsonpath_ng.ext import parse as _jsonpath_parse


class AssertKeywords:
    """断言类关键字。全部基于最近一次响应（ctx.last_response）。"""

    def _extract_jsonpath(self, path: str):
        # 用 jsonpath 从响应 JSON 中取值：匹配不到直接判失败，便于定位断言错误
        body = self.ctx.last_response.json()
        expr = _jsonpath_parse(path)
        matches = [m.value for m in expr.find(body)]
        if not matches:
            raise AssertionError(f"JSONPath 未匹配到任何值: {path}")
        # 单个匹配返回标量，多个匹配返回列表
        return matches[0] if len(matches) == 1 else matches

    def assert_status(self, expected: int):
        # 校验 HTTP 状态码
        actual = self.ctx.last_response.status_code
        assert actual == expected, f"状态码不符: 期望 {expected}, 实际 {actual}"

    def assert_jsonpath(self, path: str, expected):
        # 校验响应体中指定路径的值
        actual = self._extract_jsonpath(path)
        if actual == expected:
            return
        # 失败时若后端返回了 msg 字段，附加到错误信息中，便于快速定位业务原因
        msg_hint = ""
        try:
            body = self.ctx.last_response.json()
            if isinstance(body, dict) and body.get("msg"):
                msg_hint = f"  | 后端msg: {body['msg']}"
        except Exception:
            pass
        raise AssertionError(f"JSONPath [{path}] 不符: 期望 {expected!r}, 实际 {actual!r}{msg_hint}")

    def assert_contains(self, expected: str):
        # 校验原始响应文本中是否包含指定片段（不解析 JSON，适用于非 JSON 响应）
        text = self.ctx.last_response.text
        assert expected in text, f"响应体不包含: {expected!r}"

    def assert_gt(self, path: str, value):
        # 校验 JSONPath 取到的数值大于给定值
        actual = self._extract_jsonpath(path)
        assert actual > value, f"JSONPath [{path}] 不大于 {value}: 实际 {actual!r}"

    def assert_lt(self, path: str, value):
        # 校验 JSONPath 取到的数值小于给定值
        actual = self._extract_jsonpath(path)
        assert actual < value, f"JSONPath [{path}] 不小于 {value}: 实际 {actual!r}"