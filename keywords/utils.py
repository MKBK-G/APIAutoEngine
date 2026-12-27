import time
from datetime import datetime


class UtilKeywords:
    """工具类关键字：日志、等待、生成时间戳、按环境跳过。"""

    def log(self, message: str):
        # 打印前先解析占位符，YAML 中可直接 log: "token = ${token}"
        self.ctx.log(self.ctx.resolve(message))

    def sleep(self, seconds: float):
        # 用于接口异步场景下的固定等待
        time.sleep(seconds)

    def gen_timestamp(self, name: str = "timestamp"):
        # 生成 yyyyMMddHHmmss 格式时间戳并存入变量，常用于构造唯一的企业名/信用代码
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        self.ctx.set_var(name, ts)

    def skip_unless_base_url(self, contains: str):
        """当前环境 base_url 不含指定片段时跳过用例。

        用于把只适用于某一环境的用例（如 perf 环境的模型调用）限定在该环境执行，
        避免默认 --env vland 时误跑并产生大量无关失败。
        """
        base_url = str(self.ctx.get_var("base_url", ""))
        if contains not in base_url:
            import pytest

            pytest.skip(f"该用例仅在 base_url 含 '{contains}' 的环境执行，当前: {base_url}")
