import time
from datetime import datetime


class UtilKeywords:
    """工具类关键字：日志、等待、生成时间戳。"""

    def log(self, message: str):
        self.ctx.log(self.ctx.resolve(message))

    def sleep(self, seconds: float):
        time.sleep(seconds)

    def gen_timestamp(self, name: str = "timestamp"):
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        self.ctx.set_var(name, ts)