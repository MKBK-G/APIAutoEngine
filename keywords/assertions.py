from jsonpath_ng.ext import parse as _jsonpath_parse


class AssertKeywords:
    def assert_no_business_data(self):
        body = self.ctx.last_response.json()
        if any(body.get(key) for key in ("data", "rows", "token")):
            raise AssertionError("响应包含非预期业务数据")

    def assert_rows(self, fields, contains_id=None):
        rows = self._extract_jsonpath("$.data")
        assert isinstance(rows, list) and rows, "列表为空"
        for row in rows:
            for key, value in fields.items():
                if key not in row or row[key] != value:
                    raise AssertionError(f"返回记录不符合筛选条件 {key}")
        if contains_id is not None and not any(row["id"] == contains_id for row in rows):
            raise AssertionError("筛选后未找到目标记录")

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

    def assert_rejection(self, code):
        assert str(code) not in ("0", "200", "None"), "请提供失败业务码"
        self.assert_jsonpath("$.code", code)
        assert not self.ctx.last_response.json().get("token")

    def assert_access_denied(self, expected):
        response = self.ctx.last_response
        body = response.json()
        assert expected in (401, 403)
        if response.status_code != expected and str(body.get("code")) != str(expected):
            raise AssertionError(f"未返回预期拒绝码 {expected}，HTTP {response.status_code}，业务码 {body.get('code')}，数据非空 {bool(body.get('data'))}")
        assert not body.get("data") and not body.get("rows") and not body.get("token")

    def assert_excludes(self, forbidden):
        assert forbidden is not None and str(forbidden).strip()
        assert str(forbidden) not in self.ctx.last_response.text

    def assert_download(self):
        response = self.ctx.last_response
        assert response.content
        assert "json" not in response.headers.get("Content-Type", "").lower()
        assert response.content.startswith((b"PK", bytes.fromhex("D0CF11E0"))), "未收到 Excel 文件"

    def assert_export_company(self, name):
        from io import BytesIO
        from openpyxl import load_workbook
        book = load_workbook(BytesIO(self.ctx.last_response.content), read_only=True)
        try:
            book.active.reset_dimensions()
            if not any(name in row for row in book.active.values):
                raise AssertionError("导出表中没有目标企业")
        finally:
            book.close()

    def assert_summary(self, checks):
        """按响应字段校验分页、汇总值及记录完整性。"""
        from decimal import Decimal
        body = self.ctx.last_response.json()
        data = body["data"]
        if isinstance(data, list):
            assert data, "缺少可核对的业务记录"
            if "total" in body:
                assert len(data) <= int(body["total"])
        for key in checks.get("fields", []):
            for row in data if isinstance(data, list) else [data]:
                assert row.get(key) is not None, f"缺少字段 {key}"
        for key, variable in checks.get("save", {}).items():
            self.ctx.set_var(variable, data[key])
        for key, variable in checks.get("sums", {}).items():
            if "total" in body:
                assert len(data) == int(body["total"]), "汇总需要读取全部分页"
            count = sum(Decimal(str(row[key])) for row in data)
            expected = self.ctx.get_var(variable)
            if expected is None:
                self.ctx.set_var(variable, str(count))
            else:
                assert count == Decimal(str(expected)), f"{key} 合计与 {variable} 不一致"
