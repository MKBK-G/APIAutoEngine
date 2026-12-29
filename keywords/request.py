from core.logger import logger


class RequestKeywords:
    """HTTP 请求类关键字。ctx 与 client 由 KeywordLibrary 注入。"""

    def send_request(self, method: str, url: str, headers=None, params=None, json=None, data=None, **kwargs):
        # 先解析 ${var} 占位符（Engine 已解析过一次，这里兜底保证关键字单独调用也安全）
        url = self.ctx.resolve(url)
        headers = self.ctx.resolve(headers)
        params = self.ctx.resolve(params)
        json = self.ctx.resolve(json)
        data = self.ctx.resolve(data)

        from urllib.parse import urlsplit
        path = urlsplit(url).path
        if method.upper() == "POST" and path.rstrip("/").endswith((
                "/enterprise/chat/completions", "/enterprise/gen/image/generate",
                "/enterprise/gen/video/submit", "/v1/chat/completions")):
            if getattr(self, "_generation_calls", 0) >= 3:
                raise AssertionError("单条用例最多生成三次")
            self._generation_calls = getattr(self, "_generation_calls", 0) + 1
            kwargs["allow_redirects"] = False
        if path.rstrip("/").endswith("/admin-api/ops/model/edit"):
            raise ValueError("已禁止模型调价")
        reserved = self.ctx.get_var("verification_mobile")
        if reserved and str(reserved) in str((url, params, json, data, kwargs)):
            if not (method.upper() == "POST" and url == "/admin-api/portal/home/company/verify-code"
                    and isinstance(json, dict) and json.get("mobile") == reserved
                    and self.client.base_url == "https://tec.vlanddigital.com/model-hub-api"):
                raise ValueError("入驻短信专用号码禁止用于此接口")
            kwargs["allow_redirects"] = False
        logger.info(f"--> {method.upper()} {url}")
        # kwargs 原样透传给底层 requests，支持单次请求覆盖 timeout、stream 等参数
        resp = self.client.request(
            method, url, headers=headers, params=params, json=json, data=data, **kwargs
        )
        # 缓存本次响应，后续断言/提取关键字都基于它工作
        self.ctx.last_response = resp
        logger.info(f"<-- {resp.status_code} ({len(resp.content)} bytes)")
        return resp

    # 以下为便捷方法：YAML 中可直接写 send_get / send_post 等，参数原样透传
    def send_get(self, url: str, **kwargs):
        return self.send_request("GET", url, **kwargs)

    def send_post(self, url: str, **kwargs):
        return self.send_request("POST", url, **kwargs)

    def send_put(self, url: str, **kwargs):
        return self.send_request("PUT", url, **kwargs)

    def send_delete(self, url: str, **kwargs):
        return self.send_request("DELETE", url, **kwargs)

    def send_patch(self, url: str, **kwargs):
        return self.send_request("PATCH", url, **kwargs)
