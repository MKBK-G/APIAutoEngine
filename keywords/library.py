from core.context import TestContext
from core.http_client import HttpClient
from keywords.request import RequestKeywords
from keywords.assertions import AssertKeywords
from keywords.variables import VariableKeywords
from keywords.utils import UtilKeywords


class KeywordLibrary(RequestKeywords, AssertKeywords, VariableKeywords, UtilKeywords):
    """统一关键字库：聚合所有关键字能力，供代码式与 YAML 用例共用。"""

    def __init__(self, context: TestContext):
        self.ctx = context
        cfg = context.env_config
        self.client = HttpClient(
            base_url=cfg.get("base_url", ""),
            timeout=cfg.get("timeout", 10),
            headers=cfg.get("headers"),
        )