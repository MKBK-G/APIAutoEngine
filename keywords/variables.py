class VariableKeywords:
    """变量类关键字：赋值、提取、读取。"""

    def set_var(self, name: str, value):
        self.ctx.set_var(name, self.ctx.resolve(value))

    def extract(self, name: str, jsonpath: str):
        value = self._extract_jsonpath(jsonpath)
        self.ctx.set_var(name, value)

    def get_var(self, name: str, default=None):
        return self.ctx.get_var(name, default)