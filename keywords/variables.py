class VariableKeywords:
    """变量类关键字：赋值、提取、读取。"""

    def set_var(self, name: str, value):
        # 赋值前先解析 value 中的占位符，支持 var_a = ${var_b} 这类引用
        self.ctx.set_var(name, self.ctx.resolve(value))

    def extract(self, name: str, jsonpath: str):
        # 从最近一次响应中提取值并存入变量池，供后续步骤用 ${name} 引用
        value = self._extract_jsonpath(jsonpath)
        self.ctx.set_var(name, value)

    def get_var(self, name: str, default=None):
        return self.ctx.get_var(name, default)