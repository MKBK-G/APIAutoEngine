from core.logger import logger


class RequestKeywords:
    """HTTP 请求类关键字。ctx 与 client 由 KeywordLibrary 注入。"""

    def send_request(self, method: str, url: str, headers=None, params=None, json=None, data=None):
        url = self.ctx.resolve(url)
        headers = self.ctx.resolve(headers)
        params = self.ctx.resolve(params)
        json = self.ctx.resolve(json)
        data = self.ctx.resolve(data)

        logger.info(f"--> {method.upper()} {url}")
        resp = self.client.request(method, url, headers=headers, params=params, json=json, data=data)
        self.ctx.last_response = resp
        logger.info(f"<-- {resp.status_code} ({len(resp.content)} bytes)")
        return resp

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