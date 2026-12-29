import re
import time

from core.logger import logger


class ChatKeywords:
    """企业端「应用生文」模型调用关键字。

    对应接口契约（默认模块.swagger.json）：
      POST /admin-api/login                              -> 登录，token 在响应顶层
      GET  /admin-api/enterprise/chat/models                        -> 已授权可用的生文模型
      POST /admin-api/enterprise/chat/session                       -> 新建会话（绑定模型）
      POST /admin-api/enterprise/chat/completions                   -> SSE 流式对话
      GET  /admin-api/enterprise/chat/session/{sessionId}/messages  -> 会话消息（取助手回复）

    前置条件中的「模型范围勾选」「充值到账」属于 UI 与数据准备，本关键字只覆盖
    「模型广场 -> 逐个调用已授权模型 -> 校验回复落库」这条主链路。
    """

    # SSE 帧之间以空行分隔
    _FRAME_SPLIT = re.compile(r"\r?\n\r?\n")

    # ---------------- 登录与鉴权 ----------------

    def company_login(self, username, password, code="", token_var="company_token"):
        """企业端登录并把 token 写入变量池；变量池已有登录态时直接复用。"""
        token = self.ctx.get_var(token_var)
        if token:
            logger.info(f"已存在 {token_var}，跳过登录")
            return token

        payload = {"username": username, "password": password, "code": code}
        resp = self.send_request("POST", "/admin-api/login", json=payload)
        body = self._assert_business_ok(resp, "企业端登录")
        token = body.get("token") or (body.get("data") or {}).get("token")
        if not token:
            raise AssertionError(f"登录响应未返回 token: {body}")
        self.ctx.set_var(token_var, token)
        return token

    def _auth_headers(self, token_var="company_token"):
        # 组装 Bearer 头；Content-Type 由环境级默认头兜底
        token = self.ctx.get_var(token_var)
        if not token:
            raise AssertionError(f"缺少登录态 {token_var}，请先执行 company_login")
        return {"Authorization": f"Bearer {token}"}

    # ---------------- 模型列表 ----------------

    def fetch_chat_models(self, models_var="chat_models"):
        """读取当前登录人可用（已授权）的生文模型，存入变量池。"""
        resp = self.send_request("GET", "/admin-api/enterprise/chat/models", headers=self._auth_headers())
        body = self._assert_business_ok(resp, "查询可用生文模型")
        data = body.get("data")
        # 兼容 data 为 list / 分页对象两种返回形态
        if isinstance(data, dict):
            models = data.get("list") or data.get("records") or data.get("models") or []
        elif isinstance(data, list):
            models = data
        else:
            models = []

        self.ctx.set_var(models_var, models)
        codes = ", ".join(str(m.get("modelCode")) for m in models)
        logger.info(f"已授权生文模型共 {len(models)} 个: {codes}")
        return models

    # ---------------- 单个模型调用 ----------------

    def create_chat_session(self, model_id, session_var="session_id", **extra):
        """新建会话并绑定模型，返回 sessionId（后续发消息的凭据）。"""
        payload = {"modelId": model_id}
        # extra 用于后端要求附加字段（如 scene）时在 YAML 中临时补充，无需改代码
        payload.update(extra)
        resp = self.send_request(
            "POST", "/admin-api/enterprise/chat/session", headers=self._auth_headers(), json=payload
        )
        body = self._assert_business_ok(resp, "新建会话")
        data = body.get("data")
        sid = (data.get("sessionId") or data.get("id")) if isinstance(data, dict) else data
        if sid is None:
            raise AssertionError(f"新建会话未返回 sessionId: {body}")
        self.ctx.set_var(session_var, sid)
        return sid

    def send_chat(self, content="你好", session_var="session_id", timeout=120, **extra):
        """发起流式对话并消费整段 SSE。

        契约：HTTP 200 + text/event-stream；业务错误通过 event:error 帧返回，
        正常收尾为 event:done（或 data: [DONE]），因此不能只靠 HTTP 状态码判断成功。
        """
        sid = self.ctx.get_var(session_var)
        if sid is None:
            raise AssertionError(f"缺少会话变量 {session_var}，请先执行 create_chat_session")

        # 显式声明接受事件流，避免网关按 JSON 处理导致响应被缓冲或改写
        headers = dict(self._auth_headers())
        headers["Accept"] = "text/event-stream"
        payload = {"sessionId": sid, "content": content}
        payload.update(extra)
        resp = self.send_request(
            "POST",
            "/admin-api/enterprise/chat/completions",
            headers=headers,
            json=payload,
            timeout=timeout,
        )
        if resp.status_code != 200:
            raise AssertionError(f"流式对话 HTTP 异常: {resp.status_code}, 响应: {resp.text[:300]}")

        # requests 非 stream 模式会读完整个响应体，SSE 文本可一次性取得
        text = resp.text or ""
        self.ctx.set_var("last_sse", text)
        events = [f["event"] for f in self._parse_sse(text) if f["event"]]
        logger.info(f"SSE 事件序列: {events}")
        if "error" in events:
            raise AssertionError(f"流式对话返回 error 帧: {self._error_frame(text)}")
        if "done" not in events and "[DONE]" not in text:
            raise AssertionError(f"流式对话未以 done 收尾，事件序列: {events}")
        return text

    def assert_chat_reply(self, session_var="session_id", reply_var="last_reply", retries=5, interval=1.0):
        """回查会话消息，确认助手回复已完成且正文非空（消息落库异步，故带重试）。"""
        sid = self.ctx.get_var(session_var)
        if sid is None:
            raise AssertionError(f"缺少会话变量 {session_var}，请先执行 create_chat_session")

        # 生成中的状态，遇到则继续轮询；空正文同样视为未完成
        pending = {"", "PENDING", "RUNNING", "THINKING", "GENERATING", "STREAMING"}
        last, content = None, ""
        for _ in range(max(1, int(retries))):
            resp = self.send_request(
                "GET",
                f"/admin-api/enterprise/chat/session/{sid}/messages",
                headers=self._auth_headers(),
                params={"pageNum": 1, "pageSize": 50},
            )
            body = self._assert_business_ok(resp, "查询会话消息")
            data = body.get("data")
            if isinstance(data, dict):
                messages = data.get("messages") or data.get("list") or data.get("records") or []
            elif isinstance(data, list):
                messages = data
            else:
                messages = []

            assistants = [m for m in messages if str(m.get("role")).upper() == "ASSISTANT"]
            if assistants:
                last = assistants[-1]
                status = str(last.get("status") or "").upper()
                content = (last.get("content") or "").strip()
                if status in ("ERROR", "FAILED"):
                    raise AssertionError(
                        f"助手回复失败: {last.get('errorCode')} {last.get('errorMsg')}"
                    )
                if content and status not in pending:
                    break
            time.sleep(interval)

        if not last:
            raise AssertionError(f"会话 {sid} 中未找到助手回复")
        if not content:
            raise AssertionError(f"助手回复正文为空，状态: {last.get('status')}")
        self.ctx.set_var(reply_var, content)
        return content

    # ---------------- 批量调用全部已授权模型 ----------------

    def call_all_chat_models(self, content="你好", timeout=120, models_var="chat_models", result_var="chat_call_result"):
        """逐个调用已授权生文模型，各发送一次 content 并校验回复落库。

        单个模型失败不阻断其余模型，循环结束后统一汇总；存在失败即整体断言失败。
        """
        models = self.ctx.get_var(models_var)
        if not models:
            models = self.fetch_chat_models(models_var=models_var)
        if not models:
            raise AssertionError("没有已授权生文模型，请先在「模型范围控制」中勾选全部模型")

        total = len(models)
        success, failed = [], []
        for index, model in enumerate(models, start=1):
            code = model.get("modelCode")
            logger.info(f"[{index}/{total}] 调用模型 {model.get('modelName')}({code})")
            try:
                self.create_chat_session(model.get("modelId"), session_var="session_id")
                self.send_chat(content=content, session_var="session_id", timeout=timeout)
                reply = self.assert_chat_reply(session_var="session_id")
                logger.info(f"[{index}/{total}] {code} 调用成功，回复前 40 字: {reply[:40]!r}")
                success.append(code)
            except Exception as exc:
                logger.error(f"[{index}/{total}] {code} 调用失败: {exc}")
                failed.append(f"{code}: {exc}")

        self.ctx.set_var(result_var, {"total": total, "success": success, "failed": failed})
        if failed:
            raise AssertionError(f"{len(failed)}/{total} 个模型调用失败:\n" + "\n".join(failed))
        logger.info(f"全部 {total} 个已授权生文模型调用成功")

    # ---------------- 内部工具 ----------------

    def _assert_business_ok(self, resp, action=""):
        # 后端统一响应体约定：HTTP 200 且 code == 200 才算成功
        if resp.status_code != 200:
            raise AssertionError(f"{action} HTTP 异常: {resp.status_code}, 响应: {resp.text[:300]}")
        try:
            body = resp.json()
        except ValueError:
            raise AssertionError(f"{action} 响应不是 JSON: {resp.text[:300]}")
        if isinstance(body, dict) and body.get("code") not in (None, 200):
            raise AssertionError(f"{action} 业务失败: code={body.get('code')}, msg={body.get('msg')}")
        return body

    def _parse_sse(self, text):
        # 按空行切帧，逐行解析 event:/data:，data 多行时用换行拼接
        frames = []
        for block in self._FRAME_SPLIT.split(text or ""):
            event, data = None, []
            for line in block.splitlines():
                if line.startswith("event:"):
                    event = line[len("event:"):].strip()
                elif line.startswith("data:"):
                    data.append(line[len("data:"):].lstrip())
            if event or data:
                frames.append({"event": event, "data": "\n".join(data)})
        return frames

    def _error_frame(self, text):
        # 命中 event:error 时返回该帧原文，便于定位后端错误原因
        for block in self._FRAME_SPLIT.split(text or ""):
            if re.search(r"event\s*:\s*error", block):
                return block.strip()[:300]
        return (text or "")[:300]
