from typing import Any, Dict, Optional

import requests


class HttpClient:
    """薄封装 requests.Session，自动拼接 base_url。"""

    def __init__(self, base_url: str, timeout: int = 10, headers: Optional[Dict[str, str]] = None):
        self.base_url = (base_url or "").rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        if headers:
            self.session.headers.update(headers)

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        url = self._build_url(url)
        kwargs.setdefault("timeout", self.timeout)
        return self.session.request(method.upper(), url, **kwargs)

    def _build_url(self, url: str) -> str:
        if url.startswith("http"):
            return url
        if not self.base_url:
            return url
        return f"{self.base_url}/{url.lstrip('/')}"