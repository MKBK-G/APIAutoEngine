from jsonpath_ng.ext import parse as _jsonpath_parse


class AssertKeywords:
    """断言类关键字。全部基于最近一次响应（ctx.last_response）。"""

    def _extract_jsonpath(self, path: str):
        body = self.ctx.last_response.json()
        expr = _jsonpath_parse(path)
        matches = [m.value for m in expr.find(body)]
        if not matches:
            raise AssertionError(f"JSONPath 未匹配到任何值: {path}")
        return matches[0] if len(matches) == 1 else matches

    def assert_status(self, expected: int):
        actual = self.ctx.last_response.status_code
        assert actual == expected, f"状态码不符: 期望 {expected}, 实际 {actual}"

    def assert_jsonpath(self, path: str, expected):
        actual = self._extract_jsonpath(path)
        if actual == expected:
            return
        msg_hint = ""
        try:
            body = self.ctx.last_response.json()
            if isinstance(body, dict) and body.get("msg"):
                msg_hint = f"  | 后端msg: {body['msg']}"
        except Exception:
            pass
        raise AssertionError(f"JSONPath [{path}] 不符: 期望 {expected!r}, 实际 {actual!r}{msg_hint}")

    def assert_contains(self, expected: str):
        text = self.ctx.last_response.text
        assert expected in text, f"响应体不包含: {expected!r}"

    def assert_gt(self, path: str, value):
        actual = self._extract_jsonpath(path)
        assert actual > value, f"JSONPath [{path}] 不大于 {value}: 实际 {actual!r}"

    def assert_lt(self, path: str, value):
        actual = self._extract_jsonpath(path)
        assert actual < value, f"JSONPath [{path}] 不小于 {value}: 实际 {actual!r}"