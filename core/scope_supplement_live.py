"""Opt-in headless enterprise check. No live call on import or test discovery."""
import base64
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import http.client
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import ssl
import subprocess
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if __package__:
    from core import scope_supplement as check
else:
    sys.path.insert(0, str(HERE))
    import scope_supplement as check

require = check.require
PREFIX = "/model-hub-api/admin-api"
ROUTES = {
    "public": ("GET", "/login/public-key"),
    "login": ("POST", "/login"),
    "status": ("GET", "/account/status"),
    "current": ("GET", "/enterprise/employee/current"),
    "company": ("POST", "/enterprise/model-scope/company/list"),
    "department": ("POST", "/enterprise/model-scope/dept/list"),
    "personal": ("GET", "/enterprise/my-api/model/list"),
}
PLAN = [(step, None) for step in ("public", "login", "status", "current")] + [
    (view, vendor) for vendor in check.VENDORS.values() for view in ("company", "department")
] + [("personal", None)]
FIELDS = {
    "public": "publicKey algorithm hash",
    "login": "msg token",
    "status": "canLogin",
    "current": "role status companyId deptId phone",
    "company": "modelId modelName modelCode capability enterpriseEnabled enabledDepts deptId",
    "department": ("deptId enabledModelCount companyEnabledModelCount children modelId "
                   "modelName modelCode capability enterpriseEnabled deptEnabled"),
    "personal": "id modelCode modelName authorized status",
}


def stamp():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="milliseconds")


def preflight():
    """Check only the ten trusted enterprise templates. Never execute the generic runner."""
    import yaml
    manifest = json.loads((HERE / "manifest_enterprise.json").read_text("utf8"))
    expected = {"API-A-E": ("current", None), "API-KEY-E-MODEL": ("personal", None)}
    for code, vendor in check.VENDORS.items():
        expected["API-03M-E-" + code] = ("company", vendor)
        expected["API-03M-E-" + code + "-DEPT"] = ("department", vendor)
    for case, (view, vendor) in expected.items():
        path = ROOT / "tests/testcases/token_readonly/企业端" / (case + ".yaml")
        source = path.read_bytes()
        require(not path.is_symlink() and sha256(source).hexdigest() == manifest[case], "manifest")
        method, route = ROUTES[view]
        request = yaml.safe_load(source)["case"]["steps"][0]["send_" + method.lower()]
        require(request["url"] == "$" + "{base_url}/admin-api" + route and
                request.get("json") == ({"cloudVendor": vendor} if vendor else None), "template")
    require(len(PLAN) == len(set(PLAN)) == 13, "plan")


# Use only the public site projection. No workbench settings or old account bindings.
ORIGIN_CHECK = r"""
const fs = require('node:fs'), crypto = require('node:crypto');
const [portal, approved, api] = JSON.parse(fs.readFileSync(0,'utf8'));
const urls = [portal, approved, api].map(v => new URL(v));
if (urls.some(u => u.protocol !== 'https:' || u.username || u.password || u.search || u.hash)
    || urls[0].href.replace(/\/$/,'') !== urls[1].href.replace(/\/$/,'')
    || urls[2].pathname !== '/model-hub-api/admin-api/') process.exit(2);
const digest = u => crypto.createHash('sha256').update(u.origin,'utf8').digest('hex');
if (digest(urls[0]) !== digest(urls[2])) process.exit(2);
process.stdout.write(JSON.stringify([urls[2].origin,digest(urls[0])]));
"""


def public_site():
    studio = Path("E:/Application/dsh-testbench/studio")
    path = studio / "data/studio.db"
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("pragma query_only=on")
        revision, environment, portal, found = db.execute("""
          select rev, json_extract(body,'$.settings.environment'), json_extract(body,'$.settings.baseUrl'),
          (select count(*) from json_each(body,'$.cases') where json_extract(value,'$.id')='SMK-01')
          from versions where rev=142
        """).fetchone()
    finally:
        db.close()
    require(revision == 142 and environment == "测试环境" and found == 1, "site_revision")
    code = (studio / "execution.cjs").read_text("utf8")
    pinned, service = [re.search("^const " + key + "='([^']+)'", code, re.M)[1]
                       for key in ("portal", "service")]
    proc = subprocess.run(["E:/Application/node/node.exe", "-e", ORIGIN_CHECK],
                          input=json.dumps([portal, pinned, service]).encode(), timeout=8,
                          env={"SystemRoot": os.environ["SystemRoot"]},
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    require(proc.returncode == 0, "origin")
    origin, approved = json.loads(proc.stdout)
    parsed = urlsplit(origin)
    require(parsed.scheme == "https" and parsed.hostname and not parsed.path and
            not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
            and sha256(origin.encode()).hexdigest() == approved, "origin")
    return parsed.hostname, parsed.port or 443


def project(raw, kind):
    allowed = set(FIELDS[kind].split()) | {"code", "data"}

    def select(items):
        out = {}
        for field, value in items:
            if field in allowed:
                require(field not in out, "duplicate_json_field")
                out[field] = value
        return out

    payload = json.loads(raw, object_pairs_hook=select)
    require(type(payload) is dict and type(payload.get("code")) is int and
            payload["code"] == 200, "business_code")
    if kind == "login":
        token = payload.get("token")
        require(payload.get("msg") == "操作成功" and type(token) is str and token.strip()
                and token.isascii() and not re.search(r"[\s\x00-\x1f\x7f]", token), "login_response")
        return token
    require("data" in payload and payload["data"] is not None, "data_missing")
    return payload["data"]


def login_body(spec, pair):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    require(spec.get("algorithm") in ("RSA-OAEP", "RSA/ECB/OAEPWithSHA-256AndMGF1Padding")
            and spec.get("hash") == "SHA-256", "login_algorithm")
    public = spec["publicKey"].strip().encode("ascii")
    key = (serialization.load_pem_public_key(public) if public.startswith(b"-----BEGIN PUBLIC KEY")
           else serialization.load_der_public_key(base64.b64decode(public, validate=True)))
    require(isinstance(key, rsa.RSAPublicKey) and key.key_size >= 2048, "login_public_format")
    encrypted = key.encrypt(pair[1].encode(), padding.OAEP(
        mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    return {"username": pair[0], "password": base64.b64encode(encrypted).decode(), "code": ""}


def run_session(connection, pair, report):
    """No redirects, retry adapters, proxies, cookie jar, general URL input or disk cache."""
    token = None
    calls = report["requests"]

    def fetch(kind, vendor=None, login=None):
        require(len(calls) < len(PLAN) and PLAN[len(calls)] == (kind, vendor), "out_of_order")
        method, path = ROUTES[kind]
        require((kind == "login") == (login is not None), "login_payload")
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if kind not in ("public", "login"):
            require(token, "no_session")
            headers["Authorization"] = "Bearer " + token
        data = {"cloudVendor": vendor} if vendor else login
        body = json.dumps(data).encode() if data is not None else None
        report["stage"] = kind
        event = {"step": kind, "time": stamp()}
        calls.append(event)
        connection.request(method, PREFIX + path, body=body, headers=headers)
        with connection.getresponse() as response:
            event["http"] = response.status
            require(response.status == 200, "http_status")
            require(response.headers.get_content_type() == "application/json", "content_type")
            raw = response.read(4_194_305)
            require(len(raw) <= 4_194_304, "body_limit")
            value = project(raw, kind)
            event["code"] = 200
            return value

    try:
        spec = fetch("public")
        report["stage"] = "login_prepare"
        token = fetch("login", login=login_body(spec, pair))
        require(fetch("status").get("canLogin") is True, "can_login")
        current = fetch("current")
        require(current.get("role") == "ENTERPRISE_ADMIN" and current.get("status") == "NORMAL"
                and current.get("phone") == pair[0], "identity")
        counts = Counter(integer=0, string=0)
        for field in ("companyId", "deptId"):
            check.identifier(current.get(field), counts)
        report["identity_types"] = counts
        del current, pair, spec
        check.sequence(fetch, report["checks"])
        require(len(calls) == len(PLAN), "incomplete")
        report["stage"] = "completed"
    finally:
        token = None
        connection.close()


# Static local bridge. Only anonymous pipes carry volatile pixels and word boxes.
# One engine, one language, no alternate recognizers and no image files.
BRIDGE = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($engine.RecognizerLanguage.LanguageTag -cne 'zh-Hans-CN') {exit 2}
$await = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
}
$method = $await.MakeGenericMethod([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::WriteLine('ready')
while ($line = [Console]::ReadLine()) {
    $frame = $line | ConvertFrom-Json
    $buf = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer(
        [Convert]::FromBase64String($frame.b))
    $bmp = [Windows.Graphics.Imaging.SoftwareBitmap]::CreateCopyFromBuffer(
        $buf, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [int]$frame.w, [int]$frame.h)
    try {
        $job = $method.Invoke($null, @($engine.RecognizeAsync($bmp)))
        $result = $job.GetAwaiter().GetResult()
        $lines = @()
        foreach ($item in $result.Lines) {
            $words = @()
            foreach ($word in $item.Words) {
                $rect = $word.BoundingRect
                $words += ,@($word.Text, $rect.X, ($rect.X + $rect.Width))
            }
            $lines += ,$words
        }
        [Console]::WriteLine((ConvertTo-Json -InputObject $lines -Compress -Depth 5))
    } finally { $bmp.Dispose() }
}
"""


@contextmanager
def recognizer():
    import threading
    root = Path(os.environ["SystemRoot"])
    shell = root / "System32/WindowsPowerShell/v1.0/powershell.exe"
    args = [str(shell), "-NoProfile", "-NoLogo", "-NonInteractive", "-EncodedCommand",
            base64.b64encode(BRIDGE.encode("utf-16le")).decode()]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as child:
        watchdog = threading.Timer(30, child.kill)
        watchdog.start()
        try:
            require(child.stdout.readline(128).strip() == b"ready", "recognizer_profile")

            def read_words(image):
                with image.convert("RGBA") as rgba:
                    value = base64.b64encode(rgba.tobytes("raw", "BGRA")).decode("ascii")
                frame = json.dumps(dict(w=image.width, h=image.height, b=value))
                child.stdin.write(frame.encode("ascii") + b"\n")
                child.stdin.flush()
                return json.loads(child.stdout.readline(65536))

            yield read_words
        finally:
            child.stdin.close()
            child.wait()
            watchdog.cancel()
            watchdog.join()
    require(child.returncode == 0, "recognizer_exit")


def enterprise_input(source):
    from PIL import Image
    if __package__:
        from core.login_input import use_input
    else:
        from login_input import use_input
    folder = Path(os.environ["APPDATA"]) / "orca/agent-session-attachments"
    path = Path(source)
    require(path.is_absolute() and path.resolve(strict=True).parent.parent == folder.resolve()
            and path.suffix.lower() == ".png" and not path.is_symlink(), "input_reference")
    verified = []
    with recognizer() as reader, Image.open(path, formats=["PNG"]) as image:
        use_input("enterprise", image, None, reader, verified.append)
    require(len(verified) == 1, "input_count")
    return verified.pop()


def main():
    logging.disable(sys.maxsize)
    report = {"stage": "preflight", "requests": [], "checks": {}}
    try:
        require(sys.argv[1:] == ["--exclusive-enterprise-once"] and not sys.stdin.isatty()
                and sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site,
                "explicit_release_required")
        import site
        sys.path.append(site.getusersitepackages())
        preflight()
        report["stage"] = "site"
        host, port = public_site()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED, "tls")
        report["stage"] = "input"
        pair = enterprise_input(sys.stdin.read(2048).rstrip("\r\n"))
        report["stage"] = "connect"
        connection = http.client.HTTPSConnection(host, port, timeout=12, context=context)
        connection.set_debuglevel(0)
        run_session(connection, pair, report)
        del pair
    except check.Blocked as exc:
        report["blocked"] = exc.args[0]
    except BaseException:
        report["blocked"] = "stopped"
    return report


if __name__ == "__main__":
    result = main()
    result["closed"] = stamp()
    print(json.dumps(result, ensure_ascii=True))
    sys.exit(2 if "blocked" in result else 1 if any(
        not row["strict_int64"] or row.get("controls", "both") != "both"
        or row.get("tx_coverage", "complete") != "complete"
        or row.get("authorized_controls", "both") != "both"
        or row.get("enterprise_controls", "both") != "both"
        for row in result["checks"].values()) or result["identity_types"]["string"] else 0)
