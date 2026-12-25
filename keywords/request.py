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
