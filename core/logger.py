import logging
import sys


def _setup() -> logging.Logger:
    log = logging.getLogger("api_engine")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", datefmt="%H:%M:%S")
    )
    log.addHandler(handler)
    log.propagate = False
    return log


logger = _setup()