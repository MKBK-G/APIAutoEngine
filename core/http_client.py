from typing import Any, Dict, Optional

import requests


class HttpClient:
    """薄封装 requests.Session，自动拼接 base_url。

    使用 Session 的好处：连接复用（keep-alive）、默认 headers 统一维护，
    后续如需 cookie 保持登录态也天然支持。
    """

    def __init__(self, base_url: str, timeout: int = 10, headers: Optional[Dict[str, str]] = None):
        # 去掉末尾斜杠，避免拼出 // 或多余的分隔符
        self.base_url = (base_url or "").rstrip("/")
        # 默认超时，单次请求可通过 kwargs 覆盖
        self.timeout = timeout
        self.session = requests.Session()
        # 环境级公共 headers（如 Accept、Content-Type）一次性写入 Session
        if headers:
            self.session.headers.update(headers)

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        # 统一在此处拼接 URL 并兜底超时，调用方无需关心
        url = self._build_url(url)
        kwargs.setdefault("timeout", self.timeout)
        return self.session.request(method.upper(), url, **kwargs)

    def _build_url(self, url: str) -> str:
        # 已是绝对地址则原样使用（例如跨域直连第三方接口）
        if url.startswith("http"):
            return url
        # 未配置 base_url 时退化为相对地址
        if not self.base_url:
            return url
        # 相对路径拼接 base_url，去掉前导斜杠防止出现双斜杠
        return f"{self.base_url}/{url.lstrip('/')}"