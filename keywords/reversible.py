"""仅限 TEC 的临时变更。每次只执行一个已指定的用例。"""
from contextlib import contextmanager
from decimal import Decimal
from uuid import uuid4


@contextmanager
def temporary_value(read, write, before, changed):
    if before == changed or read() != before:
        raise AssertionError("变更前快照不一致")
    try:
        write(changed)
        if read() != changed:
            raise AssertionError("写入回查失败")
        yield
    finally:
        current = read()
        if current != before:
            if current != changed:
                raise RuntimeError("发现并发变更，不能覆盖，需人工核对")
            write(before)
        if read() != before:
            raise RuntimeError("恢复后回查不一致")


class ReversibleKeywords:
    def _require_tec(self):
        if self.client.base_url != "https://tec.vlanddigital.com/model-hub-api":
            raise RuntimeError("限 TEC 环境")

    def _identity(self, role):
        self.login_as(role)
        info = self._business("/enterprise/employee/current", method="GET")["data"]
        if info["role"] != "ENTERPRISE_ADMIN" or info["status"] != "NORMAL":
            raise AssertionError("专用账号状态或角色不符")
        return str(info["companyId"]), self.ctx.get_var("token")

    def verify_company_toggle(self):
        self._require_tec()
        role = "toggle_employee"
        excluded = [self._identity(r)[0] for r in ("company_admin", "linked_account")]
        target, old = self._identity(role)
        if not target.isdecimal() or target in excluded:
            raise AssertionError("不能停用公共对照企业")
        self.login_as("ops_admin")
        admin = self.ctx.get_var("token")

        def detail():
            data = self._business("/ops/company/" + target, method="GET", token=admin)["data"]
            if str(data["id"]) != target:
                raise AssertionError("企业不匹配")
            return data

        def change(status):
            self._business("/ops/company/status", dict(id=target, passed=status == "NORMAL"),
                           token=admin, allow_redirects=False)

        balance = Decimal(str(detail()["pointsBalance"]))
        with temporary_value(lambda: detail()["status"], change, "NORMAL", "DISABLED"):
            previous = self.send_get("/admin-api/enterprise/employee/current",
                                     headers={"Authorization": "Bearer " + old})
            session_code = previous.json().get("code")
            self.client.session.cookies.clear()
            result = self.send_post("/admin-api/login", json=self._credentials(role),
                                    headers={"Authorization": None}, allow_redirects=False).json()
            rejected = not result.get("token") and not result.get("data") and result.get("code") != 200
            reason = any(x in str(result.get("msg")) for x in ("停用", "禁用", "冻结", "不可用", "已关闭"))
        if Decimal(str(detail()["pointsBalance"])) != balance or self._identity(role)[0] != target:
            raise AssertionError("恢复后余额或企业身份不一致")
        if not rejected or not reason:
            raise AssertionError(f"停用登录拒绝原因待核对，业务码 {result.get('code')}")
        if session_code not in (401, 403):
            raise AssertionError(f"旧会话查询返回 {session_code}，未证明新任务被阻止")

    def verify_model_scope(self, api=False):
        self._require_tec()
        code = "deepseek-v4.1-flash-api" if api else "deepseek-flash-app"
        a, first = self._identity("company_admin")
        b, second = self._identity("linked_account")
        if a == b:
            raise AssertionError("需要两个不同企业")
        self.login_as("ops_admin")
        path = "/enterprise/open-api-key/model-plaza" if api else "/enterprise/chat/models"

        def visible(token):
            rows = self._business(path, method="GET", token=token)["data"]
            return any(row["modelCode"] == code for row in rows)

        rows = self._page("/ops/model/page", dict(modelCode=code))
        model, = [row for row in rows if row["modelCode"] == code and row["status"] == "LISTED"]
        if not visible(first) or not visible(second):
            raise AssertionError("原始双端可见性不满足")
        mid = str(model["id"])

        def read():
            row = self._business("/ops/model/" + mid, method="GET")["data"]
            ids = sorted(str(i) for i in row["companyWhitelist"] or [])
            if row["companyWhitelistCount"] != len(ids) or row["modelCode"] != code:
                raise AssertionError("白名单快照不完整")
            return ids

        def write(ids):
            self._business("/ops/model/whitelist", dict(id=mid, companyIds=ids, remark="TEC SMK"),
                           allow_redirects=False)

        with temporary_value(read, write, [], [a]):
            allowed, denied = visible(first), not visible(second)
        if not visible(first) or not visible(second):
            raise AssertionError("配置恢复后企业可见性不一致")
        if not allowed or not denied:
            raise AssertionError("名单生效时双端模型可见性未符合预期")

    def verify_limit_roundtrip(self):
        self._require_tec()
        self.login_as("ops_admin")
        model, = [row for row in self._page("/ops/model/page", dict(modelCode="deepseek-flash-app"))
                  if row["modelCode"] == "deepseek-flash-app"]
        selector = {field: model[field] for field in ("capability", "cloudVendor", "vendorModelCode")}
        rules = self._page("/ops/model-rate-limit/page", selector)
        rule, = [r for r in rules if all(r[key] == value for key, value in selector.items())]
        self._business("/ops/company-limit/page", dict(pageNum=1, pageSize=5))
        def read():
            data = self._business("/ops/model-rate-limit/" + str(rule["id"]), method="GET")["data"]
            return {key: value for key, value in data.items()
                    if key not in ("createBy", "updateBy", "createTime", "updateTime")}

        def write(data):
            self._business("/ops/model-rate-limit/edit", data, allow_redirects=False)

        before = read()
        if before["id"] != rule["id"] or any(before[k] != v for k, v in selector.items()):
            raise AssertionError("规则与模型不匹配")
        changed = dict(before, remark="TEC-SMK-" + uuid4().hex[:10])
        with temporary_value(read, write, before, changed):
            if not any(row["id"] == before["id"] and row["remark"] == changed["remark"]
                       for row in self._page("/ops/model-rate-limit/page", selector)):
                raise AssertionError("列表未反映已保存的备注")

    def _test_employee(self):
        self._require_tec()
        self.login_as("company_employee")
        current = self._business("/enterprise/employee/current", method="GET")["data"]
        if current["role"] != "EMPLOYEE" or current["status"] != "NORMAL":
            raise AssertionError("员工角色或状态不符")
        company, _ = self._identity("company_admin")
        if str(current["companyId"]) != company:
            raise AssertionError("企业不匹配")
        record = self._business("/enterprise/employee/detail/" + str(current["id"]), method="GET")["data"]
        if (record["phone"] != self._credentials("company_employee")["username"]
                or any(record[k] != current[k] for k in ("id", "userId", "deptId", "role", "status"))):
            raise AssertionError("员工记录身份校验失败")
        return record

    def check_key_status(self):
        employee = self._test_employee()
        def mine():
            return self._business("/enterprise/my-api/key", method="GET",
                                  token=self.ctx.get_var("company_employee_token"))["data"]

        def key():
            rows = self._page("/enterprise/open-api-key/page", dict(keyword=employee["name"]))
            target, = [row for row in rows if row["userId"] == employee["userId"]]
            if str(target["companyId"]) != str(employee["companyId"]):
                raise AssertionError("密钥企业不匹配")
            return target

        original = key()
        baseline = mine()
        if baseline["status"] != "NORMAL" or not baseline["apiKeyHash"]:
            raise AssertionError("员工端没有可用密钥")

        def read():
            row = key()
            if row["id"] != original["id"]:
                raise AssertionError("密钥编号发生变化")
            return row["status"]

        def write(status):
            self._business("/enterprise/open-api-key/status", dict(id=original["id"], status=status))

        with temporary_value(read, write, "NORMAL", "DISABLED"):
            disabled = mine()
        restored = mine()
        if restored["status"] != "NORMAL" or restored["apiKeyHash"] != baseline["apiKeyHash"]:
            raise AssertionError("员工端原密钥未恢复")
        if disabled["status"] != "DISABLED" or disabled["apiKeyHash"] != baseline["apiKeyHash"]:
            raise AssertionError("停用期间员工端密钥状态不一致")

    def check_employee_toggle(self):
        employee = self._test_employee()
        def detail():
            return self._business("/enterprise/employee/detail/" + str(employee["id"]), method="GET")["data"]

        def write(status):
            self._business("/enterprise/employee/status", dict(ids=[employee["id"]], status=status))

        with temporary_value(lambda: detail()["status"], write, "NORMAL", "DISABLED"):
            self.client.session.cookies.clear()
            response = self.send_post("/admin-api/login", json=self._credentials("company_employee"),
                                      headers={"Authorization": None}, allow_redirects=False)
            result = response.json()
            denied = (response.status_code in (200, 401, 403) and result.get("code") not in (None, 0, 200)
                      and not result.get("token") and not result.get("data")
                      and any(t in str(result.get("msg")) for t in ("停用", "禁用", "冻结", "不可用")))
        restored = self._test_employee()
        if any(restored[k] != employee[k] for k in ("id", "deptId", "role", "assignedPointsQuota", "status")):
            raise AssertionError("员工配置未完全恢复")
        if not denied:
            raise AssertionError(f"停用拒绝语义未确认，业务码 {result.get('code')}")

    @contextmanager
    def temporary_chat_quota(self):
        from contextlib import ExitStack
        employee = self._test_employee()

        def reserve(kind, target):
            def read():
                row = self._business(f"/enterprise/{kind}/detail/{target}", method="GET",
                                     token=self.ctx.get_var("company_admin_token"))["data"]
                if kind == "dept" and (row["deptId"] != target or row["memberCount"] != 1):
                    raise AssertionError("非独立单人部门")
                if kind == "employee" and (row["id"] != target or row["deptId"] != employee["deptId"]):
                    raise AssertionError("员工部门变化")
                return None if row["assignedPointsQuotaUnlimited"] else row["assignedPointsQuota"]

            def write(value):
                self._business("/enterprise/quota/" + kind + "/adjust",
                               {kind + "Id": target, "assignedPointsQuota": value},
                               token=self.ctx.get_var("company_admin_token"), allow_redirects=False)

            before = read()
            if before is not None:
                stack.enter_context(temporary_value(read, write, before, None))

        with ExitStack() as stack:
            reserve("dept", employee["deptId"])
            reserve("employee", employee["id"])
            yield

    def check_quota(self, scope):
        from contextlib import ExitStack
        self._require_tec()
        self.login_as("ops_admin")
        model, = [m for m in self._page("/ops/model/page", {"modelCode": "hy-image-v3-app"})
                  if m["modelCode"] == "hy-image-v3-app" and m["status"] == "LISTED"]
        if Decimal(str(model["pointsUnitPrice"])) <= 1:
            raise AssertionError("模型预估费用不足以触发额度限制")
        emp = self._test_employee()
        def record(kind):
            target = emp["id" if kind == "employee" else "deptId"]
            row = self._business(f"/enterprise/{kind}/detail/{target}", method="GET")["data"]
            if kind == "dept" and (row["deptId"] != target or row["memberCount"] != 1):
                raise AssertionError("非独立单人部门")
            return row

        def limit(kind):
            row = record(kind)
            return None if row["assignedPointsQuotaUnlimited"] else row["assignedPointsQuota"]

        def change(kind, value):
            field = kind + "Id"
            target = emp["id" if kind == "employee" else "deptId"]
            self._business("/enterprise/quota/" + kind + "/adjust",
                           {field: target, "assignedPointsQuota": value}, allow_redirects=False)

        def balance():
            return self._business("/enterprise/quota/statistics", method="GET")["data"]["pointsBalance"]

        def generate():
            response = self.send_post("/admin-api/enterprise/gen/image/generate",
                                      json=dict(userId=emp["userId"], modelId=model["id"], n=1,
                                                size="1024x1024", prompt="一朵白色的云，蓝色天空"),
                                      headers={"Authorization": "Bearer " + self.ctx.get_var("company_employee_token")},
                                      timeout=120)
            self.assert_status(200)
            return response.json()

        other = "dept" if scope == "employee" else "employee"
        before = {kind: limit(kind) for kind in (scope, other)}
        start = balance()
        if start < model["pointsUnitPrice"] or before[scope] is None:
            raise AssertionError("余额不足或目标额度不适用")
        with ExitStack() as stack:
            if before[other] is not None:
                stack.enter_context(temporary_value(lambda: limit(other), lambda v: change(other, v),
                                                     before[other], None))
            low = record(scope)["consumedPoints"] + 1
            with temporary_value(lambda: limit(scope), lambda v: change(scope, v), before[scope], low):
                if balance() != start:
                    raise AssertionError("配置额度改变了余额")
                result = generate()
                message = str(result.get("msg", ""))
                if (result.get("code") == 200 or not any(x in message for x in ("额度", "限额"))
                        or ("部门" in message) != (scope == "dept")):
                    raise AssertionError(f"未确认目标额度拦截，业务码 {result.get('code')}")
                if balance() != start:
                    raise AssertionError("拦截后余额变化")
            with temporary_value(lambda: limit(scope), lambda v: change(scope, v), before[scope], None):
                result = generate()
                data = result.get("data") or {}
                if result.get("code") != 200 or not data.get("generatedCount"):
                    raise AssertionError(f"解除后未生成图片，业务码 {result.get('code')}，状态 {data.get('status')}")
        if before != {kind: limit(kind) for kind in before}:
            raise AssertionError("原额度未恢复")

    def check_department_lifecycle(self):
        employee = self._test_employee()
        initial = "SMK" + uuid4().hex[:10]
        parent = employee["deptId"]
        def find(name):
            rows = self._business("/enterprise/dept/list",
                                  dict(keyword=name, parentDeptId=parent))["data"]
            return [r for r in rows if r["deptName"] == name]
        if find(initial) or find(initial + "B"):
            raise AssertionError("部门名冲突")
        self._business("/enterprise/dept/add", dict(parentDeptId=parent, deptName=initial))
        created, = find(initial)
        target = str(created["deptId"])
        def detail():
            return self._business("/enterprise/dept/detail/" + target, method="GET")["data"]
        try:
            self._business("/enterprise/dept/edit", dict(deptId=target, parentDeptId=parent,
                                                        deptName=initial + "B", leader=employee["name"]))
            listed, = find(initial + "B")
            if str(listed["deptId"]) != target or find(initial):
                raise AssertionError("改名后列表不一致")
            row = detail()
            if row["deptName"] != initial + "B" or row["leader"] != employee["name"]:
                raise AssertionError("改名或主管回查失败")
        finally:
            row = detail()
            if (row["deptName"] not in [initial, initial + "B"] or row["memberCount"] != 0
                    or str(row["parentDeptId"]) != str(parent) or str(row["deptId"]) != target):
                raise RuntimeError("部门状态变化，无法安全清理")
            self._business("/enterprise/dept/delete/" + target)
            if find(initial) or find(initial + "B"):
                raise AssertionError("临时部门仍存在")
