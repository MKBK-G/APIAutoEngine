from core.context import TestContext
from core.http_client import HttpClient
from keywords.assertions import AssertKeywords
from keywords.business import BusinessKeywords
from keywords.reversible import ReversibleKeywords
from keywords.chat import ChatKeywords
from keywords.request import RequestKeywords
from keywords.utils import UtilKeywords
from keywords.variables import VariableKeywords


class KeywordLibrary(RequestKeywords, AssertKeywords, VariableKeywords, UtilKeywords, ChatKeywords, BusinessKeywords, ReversibleKeywords):
    """统一关键字库：聚合所有关键字能力，供代码式与 YAML 用例共用。

    通过多继承把各类关键字方法（send_post、assert_status、extract…）挂到同一个对象上，
    Engine 只需对这一个对象做 getattr 反射，即可按 YAML 中的关键字名调用。
    """

    def __init__(self, context: TestContext):
        # ctx 由 Engine 在调用关键字前做变量替换时使用，各关键字实现也依赖它
        self.ctx = context
        cfg = context.env_config
        # 依据环境配置构建唯一 HTTP 客户端，所有请求关键字共享同一个 Session
        self.client = HttpClient(
            base_url=cfg.get("base_url", ""),
            timeout=cfg.get("timeout", 10),
            headers=cfg.get("headers"),
        )
