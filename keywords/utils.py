import time
from datetime import datetime

import pytest


class UtilKeywords:
    """工具类关键字：日志、等待、生成时间戳、按环境跳过。"""

    def log(self, message: str):
        # 打印前先解析占位符，YAML 中可直接 log: "token = ${token}"
        self.ctx.log(self.ctx.resolve(message))

    def sleep(self, seconds: float):
        # 用于接口异步场景下的固定等待
        time.sleep(seconds)

    def gen_timestamp(self, name: str = "timestamp"):
        # 生成 yyyyMMddHHmmss 格式时间戳并存入变量，常用于构造唯一的企业名/信用代码
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        self.ctx.set_var(name, ts)

    def skip_unless_base_url(self, contains: str):
        """当前环境 base_url 不含指定片段时跳过用例。

        用于把只适用于某一环境的用例限定在该环境执行，
        避免默认 --env vland 时误跑并产生大量无关失败。
        """
        base_url = str(self.ctx.get_var("base_url", ""))
        if contains not in base_url:
            pytest.skip(f"该用例仅在 base_url 含 '{contains}' 的环境执行，当前: {base_url}")

    def require_onboarding_password(self):
        password = self.ctx.get_var("initial_password")
        if not password or password.startswith(("<", "$", "请", "TODO")):
            pytest.skip("未配置入驻后登录所需的 initial_password，未提交入驻申请")

    def require_company_account(self):
        if not self.ctx.get_var("accounts", {}).get("company_admin"):
            pytest.skip("未配置 VLAND_COMPANY_USERNAME 和 VLAND_COMPANY_PASSWORD")

    def manual_review(self, reason):
        pytest.skip(reason)

    def require_license(self):
        from hashlib import sha256
        from pathlib import Path
        path = Path(self.ctx.get_var("license_path"))
        if not path.is_file():
            pytest.skip("缺少营业执照测试文件")
        # 已确认的工作台截图，禁止当作执照上传。
        if sha256(path.read_bytes()).hexdigest() == "3a2e8c095491eb79adca12355396c947ba63435e77ee35743df87336ee1d29bc":
            pytest.skip("testdata/license.png 为工作台截图，需替换为测试执照")

    def prepare_application_identity(self):
        import secrets
        serial = f"{secrets.randbelow(100000000):08d}"
        self.ctx.set_var("timestamp", serial)
        alphabet = "0123456789ABCDEFGHJKLMNPQRTUWXY"
        prefix = "91110108" + serial + "A"
        checksum = -sum(alphabet.index(c) * pow(3, i, 31) for i, c in enumerate(prefix)) % 31
        self.ctx.set_var("credit_code", prefix + alphabet[checksum])

    def prepare_test_contacts(self):
        """一次生成一组业务联系方式，登录账号、验证码专用号码保持独立。"""
        import secrets
        destination = self.ctx.get_var("mail_destination", "")
        local, sep, domain = destination.partition("@")
        if not sep or not local or domain != "gmail.com":
            raise ValueError("缺少 Gmail 测试收件地址")
        suffix = f"{secrets.randbelow(10**12):012d}"
        self.ctx.variables["email"] = f"{local}+{suffix}@{domain}"
        mobile = f"199{secrets.randbelow(10**8):08d}"
        while mobile == self.ctx.get_var("verification_mobile"):
            mobile = f"199{secrets.randbelow(10**8):08d}"
        self.ctx.variables["mobile"] = mobile
