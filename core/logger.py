import logging
import sys


def _setup() -> logging.Logger:
    """构建全局单例 logger：输出到 stdout，格式带时间戳，供引擎与关键字共用。"""
    log = logging.getLogger("api_engine")
    # 已初始化过则直接复用，避免重复添加 handler 导致日志重复打印
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", datefmt="%H:%M:%S")
    )
    log.addHandler(handler)
    # 关闭向上传播，防止 root logger 的 handler 再次输出同一行日志
    log.propagate = False
    return log


logger = _setup()