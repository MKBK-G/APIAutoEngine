"""TEC 专用。只放行已核对的登录、列表、详情和统计接口。"""
import re

BASE = "https://tec.vlanddigital.com/model-hub-api"
ROOT = BASE + "/admin-api/"
GET = set("""
enterprise/chat/models enterprise/chat/scenes enterprise/employee/current
enterprise/costCenter/recharge/bill/page enterprise/costCenter/recharge/consumption/page
enterprise/costCenter/recharge/page enterprise/costCenter/recharge/statistics
enterprise/model-call-record/page enterprise/quota/statistics
government/account/current-primary government/account/page government/company/export government/company/page
ops/account/page ops/company/page portal/home/company/progress
""".split())
POST = set("""
login enterprise/employee/page enterprise/open-api-key/page
enterprise/usage-analysis/model-top10 enterprise/usage-analysis/statistics enterprise/usage-analysis/trend
government/cost-overview/company-recharge-consumption-summary/page
government/cost-overview/recharge-consumption-trend government/cost-overview/statistics
government/model-usage-statistics/cloud-vendor-usage-detail/page
government/model-usage-statistics/company-usage-detail/page
government/model-usage-statistics/model-usage-detail/page
government/dashboard/core-metrics government/dashboard/token-trend
government/dashboard/image-gen-trend government/dashboard/video-gen-trend
government/dashboard/company-token-top10
ops/companyEntryApply/page ops/cost-reconciliation/gross-profit-track
ops/cost-reconciliation/model-gross-profit-details ops/cost-reconciliation/statistics
ops/mail-record/page ops/model-call-record/page ops/model/page
ops/vendor-reconciliation/models ops/vendor-reconciliation/models/summary
ops/vendor-reconciliation/overview
""".split())


def restrict_client(client):
    if client.base_url != BASE:
        raise ValueError("仅允许 TEC 环境")
    original = client.session.request

    def checked(method, url, **kwargs):
        path = url.removeprefix(ROOT)
        allowed = path in {"GET": GET, "POST": POST}.get(method, ())
        if method == "GET" and re.fullmatch(
            r"(government/company/detail|ops/mail-record|ops/model-call-record)/[0-9]+", path
        ):
            allowed = True
        if not url.startswith(ROOT) or not allowed:
            raise ValueError("该请求不在 TEC 只读清单中")
        kwargs["allow_redirects"] = False
        return original(method, url, **kwargs)

    client.session.request = checked
