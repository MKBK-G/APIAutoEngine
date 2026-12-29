"""SMK 公共业务关键字。快照和登录态仅保留在当前用例中。"""
from decimal import Decimal
from pathlib import Path


def _id(value):
    # 在线环境会把 int64 主键序列化成十进制字符串。
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or value <= 0:
        raise ValueError("接口未提供有效的正整数 ID")
    return value


def _unique(rows, **fields):
    matches = [row for row in rows if all(row.get(k) == v for k, v in fields.items())]
    if len(matches) > 1:
        raise ValueError("查询结果不唯一，请增加筛选条件")
    return matches[0] if matches else None


class BusinessKeywords:
    def _business(self, path, payload=None, *, method="POST", token=None, public=False, **kwargs):
        if "${" in str(payload) or "<填写>" in str(payload):
            raise ValueError("业务参数未填写")
        if not public:
            token = token or self.ctx.get_var("token")
            if not token:
                raise ValueError("请先执行 login_as 或提供 token")
        headers = {"Authorization": None if public else "Bearer " + token}
        if "files" in kwargs:
            headers["Content-Type"] = None
        response = self.send_request(method, "/admin-api" + path, headers=headers,
                                     **({"params": payload} if method == "GET" else {"json": payload}),
                                     **kwargs)
        self.assert_status(200)
        body = response.json()
        if body.get("code") != 200:
            raise AssertionError(f"{path} 业务失败，code={body.get('code')}")
        return body

    def _page(self, path, query, method="POST"):
        rows = []
        for page in range(1, 101):
            result = self._business(path, dict(query, pageNum=page, pageSize=50), method=method)
            batch = result["data"]
            rows.extend(batch)
            if len(rows) == result["total"]:
                return rows
            if not batch or len(rows) > result["total"]:
                break
        raise AssertionError("分页数据不完整，停止准备测试数据")

    def _credentials(self, role):
        account = self.ctx.get_var("accounts", {}).get(role, {})
        if not account.get("username") or not account.get("password") or "<填写>" in str(account):
            raise ValueError(f"请配置 accounts.{role} 的账号和密码")
        return {key: account.get(key, "") for key in ("username", "password", "code")}

    def login_as(self, role):
        payload = self._credentials(role)
        self.client.session.cookies.clear()
        self.ctx.variables.pop("token", None)
        result = self._business("/login", payload, public=True)
        token = result.get("token") or (result.get("data") or {}).get("token")
        if not token:
            raise AssertionError("登录未返回 token")
        self.ctx.variables.update(token=token, **{role + "_token": token})
        if role in ("company_employee", "company_admin"):
            self.ctx.variables["company_token"] = token

    def verify_employee_login_rejected(self, status, error_code, role="company_employee"):
        self.client.session.cookies.clear()
        self.send_post("/admin-api/login", json=self._credentials(role),
                       headers={"Authorization": None})
        self.assert_status(status)
        self.assert_rejection(error_code)

    def verify_employee_login_success(self, role="company_employee"):
        self.login_as(role)
        employee = self._business("/enterprise/employee/current", method="GET")["data"]
        if employee["role"] != "EMPLOYEE" or employee["status"] != "NORMAL":
            raise AssertionError("需要正常状态的普通员工")
        previous = self.ctx.get_var("employee_id")
        if previous is not None and _id(previous) != _id(employee["id"]):
            raise AssertionError("登录员工与目标员工不一致")
        self.ctx.set_var("employee_id", _id(employee["id"]))

    def ensure_company(self, name):
        rows = self._page("/ops/company/page", {"companyName": name}, "GET")
        company = _unique(rows, companyName=name)
        if not company:
            raise AssertionError("未找到已配置的企业")
        self.ctx.set_var("company_id", _id(company["id"]))

    def ensure_department(self, name, parent_id=None, create=False):
        query = {"keyword": name}
        fields = {"deptName": name}
        if parent_id is not None:
            query["parentDeptId"] = fields["parentDeptId"] = parent_id
        row = _unique(self._business("/enterprise/dept/list", query)["data"], **fields)
        if row:
            dept_id = row["deptId"]
        elif create is True:
            dept_id = self._business("/enterprise/dept/add", fields)["data"]
            self._remember_created("/enterprise/dept/delete", dept_id)
        else:
            raise AssertionError("未找到部门")
        self.ctx.set_var("department_id", _id(dept_id))

    def ensure_employee(self, email, department_id=None, create_body=None):
        def find():
            return _unique(self._page("/enterprise/employee/page", {"keyword": email}), email=email)

        employee = find()
        if employee is None and create_body is not None:
            payload = dict(create_body, email=email, role="EMPLOYEE")
            if department_id is not None:
                payload["deptId"] = _id(department_id)
            self._business("/enterprise/employee/add", payload)
            employee = find()
        if not employee or employee["role"] != "EMPLOYEE":
            raise AssertionError("未找到匹配的普通员工")
        if department_id is not None and _id(employee["deptId"]) != _id(department_id):
            raise AssertionError("员工所属部门不符")
        self.ctx.set_var("employee_id", _id(employee["id"]))
        self.ctx.set_var("employee_user_id", _id(employee["userId"]))

    def save_employee_status(self, employee_id):
        employee_id = _id(employee_id)
        path = f"/enterprise/employee/detail/{_id(employee_id)}"
        employee = self._business(path, method="GET")["data"]
        if getattr(self, "_employee_dirty", False):
            raise ValueError("请先恢复之前保存的员工状态")
        if _id(employee["id"]) != employee_id or employee["role"] != "EMPLOYEE":
            raise AssertionError("目标不是指定的普通员工")
        if employee["status"] not in ("NORMAL", "DISABLED"):
            raise AssertionError("未知员工状态")
        self._employee_snapshot = (employee_id, employee["status"], self.ctx.get_var("token"))

    def set_employee_status(self, employee_id, status):
        employee_id = _id(employee_id)
        saved = getattr(self, "_employee_snapshot", None)
        if not saved or saved[0] != employee_id:
            raise ValueError("请先保存目标员工状态")
        status = {"enabled": "NORMAL", "disabled": "DISABLED"}.get(status, status)
        if status not in ("NORMAL", "DISABLED"):
            raise ValueError("状态必须为 NORMAL 或 DISABLED")
        self._employee_dirty = True
        self._business("/enterprise/employee/status", {"ids": [employee_id], "status": status},
                       token=saved[2])
        record = self._business(f"/enterprise/employee/detail/{employee_id}",
                                method="GET", token=saved[2])["data"]
        if _id(record["id"]) != employee_id or record["status"] != status:
            raise AssertionError("员工状态写入后回查不一致")
        self._employee_dirty = status != saved[1]

    def restore_employee_status(self, employee_id=None):
        if getattr(self, "_employee_dirty", False):
            target, status, _ = self._employee_snapshot
            if employee_id is not None and _id(employee_id) != target:
                raise ValueError("恢复目标与快照不符")
            self.set_employee_status(target, status)

    def ensure_balance(self, minimum):
        data = self._business("/enterprise/quota/statistics", method="GET")["data"]
        balance = data["pointsBalance"]
        if Decimal(str(balance)) < Decimal(str(minimum)):
            raise AssertionError("企业可用积分不足")
        self.ctx.set_var("points_balance", balance)

    def assert_balance_unchanged(self):
        before = self.ctx.get_var("points_balance")
        current = self._business("/enterprise/quota/statistics", method="GET")["data"]
        if before is None or Decimal(str(before)) != Decimal(str(current["pointsBalance"])):
            raise AssertionError("企业积分余额与准备阶段不一致")

    def ensure_model_access(self, model_code):
        models = self.fetch_chat_models()
        model = _unique(models, modelCode=model_code)
        if not model:
            raise AssertionError("当前账号无此对话模型使用权限")
        self.ctx.set_var("model_id", model["modelId"])

    def ensure_api_key(self, user_id, name, create=False, model_ids=None):
        query = {"keyword": name}
        rows = self._page("/enterprise/open-api-key/page", query)
        user_id = _id(user_id)
        key = _unique([row for row in rows if _id(row["userId"]) == user_id], apiKeyName=name)
        if key:
            if key["status"] != "NORMAL":
                raise AssertionError("已有密钥处于停用状态")
            key_id = key["id"]
        elif create is True and model_ids:
            payload = {"apiKeyName": name, "userId": user_id, "all": False, "modelIds": model_ids}
            key_id = self._business("/enterprise/open-api-key/add", payload)["data"]["id"]
            self._remember_created("/enterprise/open-api-key/delete", key_id)
        else:
            raise AssertionError("未找到密钥，创建时需指定模型范围")
        self.ctx.set_var("api_key_id", _id(key_id))

    def _remember_created(self, path, resource_id):
        if not hasattr(self, "_created"):
            self._created = []
        self._created.append((f"{path}/{_id(resource_id)}", self.ctx.get_var("token")))

    def cleanup_created_resources(self):
        while getattr(self, "_created", None):
            path, token = self._created[-1]
            self._business(path, token=token)
            self._created.pop()

    def create_pending_application(self, body):
        result = self._business("/potral/home/company", body, public=True)
        self.ctx.set_var("application_id", _id(result["data"]))

    def create_pending_recharge(self, amount, voucher):
        payload = {"rechargeAmount": amount, "transferVoucher": voucher}
        result = self._business("/enterprise/costCenter/recharge/apply", payload)
        self.ctx.set_var("recharge_id", _id(result["data"]))

    def upload_file(self, path, result_field="url", variable="uploaded_url"):
        file = Path(path)
        with file.open("rb") as stream:
            result = self._business("/common/upload", files={"file": (file.name, stream)})
        self.ctx.set_var(variable, result[result_field])

    def assert_pending_recharge(self):
        target = _id(self.ctx.get_var("recharge_id"))
        rows = self._page("/enterprise/costCenter/recharge/page", {"status": "PENDING_CHECK"}, "GET")
        company = _unique([row for row in rows if _id(row["id"]) == target])
        if not company or company["status"] != "PENDING_CHECK" or not company["rechargeRecordId"]:
            raise AssertionError("企业端未找到本次待核对订单")
        self.login_as("ops_admin")
        pending = self._business("/ops/rechargeRecord/listPending", method="GET")["data"]
        order = _unique(pending, rechargeRecordId=company["rechargeRecordId"])
        if not order or order["status"] != "PENDING_CHECK" or order["companyId"] != company["companyId"]:
            raise AssertionError("运营端待核对订单与企业端不一致")

    def prepare_voucher(self):
        voucher = self.ctx.get_var("step1", {}).get("body", {}).get("transferVoucher")
        if voucher and voucher != "<填写>":
            self.ctx.variables["voucher_url"] = voucher
        else:
            self.upload_file(self.ctx.get_var("voucher_path"), variable="voucher_url")

    def check_dashboard(self, months, all_metrics=False):
        from datetime import date, timedelta
        today = date.today()
        end = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        year, month = divmod(end.year * 12 + end.month - 1 - months, 12)
        start = date(year, month + 1, 1)
        payload = {"range": {1: "CURRENT_MONTH", 3: "LAST_3_MONTHS", 12: "LAST_12_MONTHS"}[months]}
        prefix = "/government/dashboard/"
        summary = self._business(prefix + "core-metrics", payload)["data"]
        metrics = [("token", "tokenUsage", "tokenUsage")]
        if all_metrics:
            metrics.extend([("image-gen", "generatedCount", "aiImageCount"),
                            ("video-gen", "generatedCount", "aiVideoCount")])
        for metric, field, total in metrics:
            rows = self._business(prefix + metric + "-trend", payload)["data"]
            assert len(rows) == (end - start).days, f"{metric} 天数不符"
            for index, row in enumerate(rows):
                day = start + timedelta(days=index)
                assert row["beginDate"] == day.isoformat()
                assert row["endDate"] == (day + timedelta(days=1)).isoformat()
                assert int(row[field]) >= 0
            assert sum(int(row[field]) for row in rows) == int(summary[total]), f"{metric} 汇总不一致"
        if not all_metrics:
            ranking = self._business(prefix + "company-token-top10", payload)["data"]
            assert isinstance(ranking, list) and len(ranking) <= 10

    def check_points_roundtrip(self):
        from uuid import uuid4
        self.login_as("linked_account")
        current = self._business("/enterprise/employee/current", method="GET")["data"]
        assert current["role"] == "ENTERPRISE_ADMIN"
        company = current["companyId"]
        enterprise_token = self.ctx.get_var("token")

        def balance():
            result = self._business("/enterprise/quota/statistics", method="GET", token=enterprise_token)
            return Decimal(str(result["data"]["pointsBalance"]))

        before = balance()
        self.login_as("ops_admin")
        tag = "SMK-19-01-" + uuid4().hex[:12]

        def adjust(direction):
            self._business("/ops/pointsAdjustRecord", dict(
                companyId=company, adjustPoints=10, adjustType=direction,
                reasonCategory="OTHER", adjustDescription=tag + "-" + direction))

        def recorded(direction):
            rows = self._business("/ops/pointsAdjustRecord/page",
                                  dict(companyId=company, pageNum=1, pageSize=20), method="GET")["data"]
            return any(str(row["companyId"]) == str(company)
                       and row["adjustDescription"] == tag + "-" + direction
                       and row["adjustType"] == direction for row in rows)

        confirmed = False
        try:
            adjust("INCREASE")
            confirmed = True
            assert balance() == before + 10, "调增后余额不符"
            assert recorded("INCREASE"), "未查到本次调增流水"
        finally:
            if confirmed or recorded("INCREASE"):
                adjust("DEDUCT")
                assert balance() == before, "冲正后余额与初始余额不一致"
                assert recorded("DEDUCT"), "未查到本次冲正流水"

    def check_company_isolation(self, resource):
        """先确认 B 的筛选条件命中，再用 A 的独立会话查询同一范围。"""
        path, method, field = {
            "calls": ("/enterprise/model-call-record/page", "GET", "memberName"),
            "bills": ("/enterprise/costCenter/recharge/bill/page", "GET", "companyId"),
            "keys": ("/enterprise/open-api-key/page", "POST", "keyword"),
        }[resource]
        paging = dict(pageNum=1, pageSize=10)

        def identity(role):
            self.client.session.cookies.clear()
            self.login_as(role)
            employee = self._business("/enterprise/employee/current", method="GET")["data"]
            if employee["role"] != "ENTERPRISE_ADMIN":
                raise AssertionError("测试账号角色异常")
            return _id(employee["companyId"])

        owner = identity("linked_account")
        rows = self._business(path, paging, method=method)["data"]
        if not rows:
            raise AssertionError("对照企业没有测试记录")
        value = {"calls": rows[0].get("memberName"), "bills": owner,
                 "keys": rows[0].get("nickName")}[resource]
        if not value:
            raise AssertionError("缺少对照筛选字段")
        query = dict(paging, **{field: value})
        control = self._business(path, query, method=method)["data"]
        if not control or rows[0] not in control:
            raise AssertionError("对照查询未命中原始记录")
        if identity("company_admin") == owner:
            raise AssertionError("两账号属于同一企业")
        own = self._business(path, paging, method=method)["data"] if resource == "bills" else []
        options = {"params": query} if method == "GET" else {"json": query}
        response = self.send_request(method, "/admin-api" + path,
                                     headers={"Authorization": "Bearer " + self.ctx.get_var("token")},
                                     **options)
        body = response.json()
        if response.status_code == 403 or str(body.get("code")) == "403":
            self.assert_access_denied(403)
            return
        self.assert_status(200)
        self.assert_jsonpath("$.code", 200)
        if body.get("data") != [] or body.get("total") != 0 or body.get("rows"):
            if own and body.get("data") == own and own != control:
                raise AssertionError("跨企业筛选返回本企业账单，未按预期拒绝或返回空列表")
            matched = any(row in control for row in (body.get("data") or []))
            raise AssertionError("返回了与对照企业一致的记录" if matched else
                                 "返回非空结果，未发现完全相同的对照记录，需核对过滤语义")


    def check_logout(self, role):
        path = {"company_admin": "/enterprise/employee/current",
                "government_admin": "/government/account/current-primary",
                "ops_admin": "/ops/account/page"}[role]
        self.login_as(role)
        token = self.ctx.get_var("token")
        params = {"pageNum": 1, "pageSize": 1} if role == "ops_admin" else {}
        if not self._business(path, params, method="GET")["data"]:
            raise AssertionError("注销前未获得有效业务数据")
        headers = {"Authorization": "Bearer " + token}
        self.send_post("/admin-api/logout", headers=headers, allow_redirects=False)
        self.assert_status(200)
        self.assert_jsonpath("$.code", 200)
        self.client.session.cookies.clear()
        self.ctx.variables.pop("token", None)
        self.ctx.variables.pop(role + "_token", None)
        if role == "company_admin":
            self.ctx.variables.pop("company_token", None)
        self.send_get("/admin-api" + path, headers=headers, params=params)
        self.assert_access_denied(401)

    def check_agency_isolation(self):
        self.login_as("government_admin")
        primary = self._business("/government/account/current-primary", method="GET")["data"]
        page = "/government/company/page"
        company = self._business(page, dict(pageNum=1, pageSize=1), method="GET")["data"][0]
        assert company["governmentId"] == primary["governmentId"]
        detail = "/government/company/detail/" + str(_id(company["companyId"]))
        assert self._business(detail, method="GET")["data"]["companyName"] == company["companyName"]
        self.login_as("government_second")
        other = self._business("/government/account/current-primary", method="GET")["data"]
        assert other["governmentId"] != primary["governmentId"]
        result = self._business(page, dict(pageNum=1, pageSize=10, keyword=company["companyName"]), method="GET")
        if result["data"] or result["total"] != 0:
            raise AssertionError("跨机关企业筛选结果非空")
        response = self.send_get("/admin-api" + detail, headers={"Authorization": "Bearer " + self.ctx.get_var("token")})
        body = response.json()
        if response.status_code not in (200, 403, 404) or body.get("code") not in (200, 403, 404):
            raise AssertionError(f"详情返回未确认业务码 {body.get('code')}")
        self.assert_no_business_data()
        self.assert_excludes(company["companyName"])

    def verify_linked_employee(self):
        self.login_as("government_admin")
        companies = self._page("/government/company/page", {}, "GET")
        self.login_as("linked_employee")
        employee = self._business("/enterprise/employee/current", method="GET")["data"]
        if employee["role"] != "EMPLOYEE" or not any(
                row["companyId"] == employee["companyId"] for row in companies):
            raise AssertionError("账号不是该机关关联企业的普通员工")

    def prepare_chat_cost_check(self, model_code):
        self.login_as("company_admin")
        self.ensure_balance(1)
        self.login_as("company_employee")
        user = self._business("/enterprise/employee/current", method="GET")["data"]
        assert user["role"] == "EMPLOYEE"
        self._chat_filter = dict(pageNum=1, pageSize=50, memberName=user["name"], capability="TEXT")
        self.ensure_model_access(model_code)
        self._chat_model = model_code
        self._previous_calls = {row["callId"] for row in self._chat_consumption()}

    def _chat_consumption(self):
        return self._business("/enterprise/costCenter/recharge/consumption/page", self._chat_filter,
                              method="GET", token=self.ctx.get_var("company_admin_token"))["data"]

    def check_chat_cost(self):
        import json
        import time
        history = self.ctx.last_response.json()["data"]
        frames = [json.loads(frame["data"]) for frame in self._parse_sse(self.ctx.get_var("last_sse"))
                  if frame["event"] == "done" and frame["data"].startswith("{")]
        assert len(frames) == 1, "未找到唯一的完成事件"
        cost = Decimal(str(frames[0]["pointsCost"]))
        assert cost == Decimal(str(history["lastRound"]["pointsCost"])), "历史消息积分不一致"
        for attempt in range(5):
            rows = [r for r in self._chat_consumption() if r["callId"] not in self._previous_calls
                    and r["modelCode"] == self._chat_model and r["memberName"] == self._chat_filter["memberName"]]
            if rows:
                break
            if attempt < 4:
                time.sleep(1)
        assert len(rows) == 1, "无法唯一匹配新增的员工模型消费流水"
        assert cost == Decimal(str(rows[0]["pointsConsumption"])), "消费明细与会话积分不一致"
