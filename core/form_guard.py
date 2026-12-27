"""Fail-closed checks for the offline synthetic login form. Never fill or submit here."""
from urllib.parse import unquote, urlsplit


def safe_login_location(origin, url):
    """Accept the exact login page or one local navigation hint, never navigate to it."""
    base = urlsplit(origin)
    if (base.scheme != "https" or not base.hostname or base.username is not None
            or origin != "https://" + base.netloc):
        return False
    login = origin + "/model-hub-admin/login"
    if url == login:
        return True
    prefix = login + "?redirect="
    if not url.startswith(prefix):
        return False
    # One decoding pass and exact matches reject extra keys, nesting and off-site URLs.
    return unquote(url[len(prefix):]) in {"/model-hub-admin/", "/model-hub-admin/navigation/workbench"}


CONTROL_FLAGS = ("same_form", "login_types", "fields_enabled", "choices_clear",
                 "other_inputs_empty", "submit_ready")

# Inspect the effective form owners (including controls linked by form=). Keep all
# values in the DOM. Disabled choices and unchecked defaults are not successful controls.
_CONTROLS = """([account, password, submit, before]) => {
    const owner = account.form;
    let scope = owner || account.parentElement;
    if (!owner) {
        while (scope && !(scope.contains(password) && scope.contains(submit))) {
            scope = scope.parentElement;
        }
    }
    const controls = owner ? Array.from(owner.elements) :
        Array.from(scope?.querySelectorAll('input,select,textarea,button') || []);
    const enabled = el => !el.matches(':disabled') && !el.closest('[aria-disabled=true]');
    const isChoice = el => el.matches('input[type=checkbox],input[type=radio],select');
    const clear = el => {
        if (!enabled(el)) return true;
        if (el.tagName === 'SELECT') {
            return !Array.from(el.options).some(o => o.selected && enabled(o) && o.value !== '');
        }
        return !el.checked;
    };
    const other = controls.filter(el => el !== account && el !== password && el !== submit);
    return {
        same_form: !!scope && account.isConnected && password.isConnected && submit.isConnected &&
            (password.form || null) === owner && (submit.form || null) === owner &&
            (!owner || controls.includes(account) && controls.includes(password)),
        login_types: account.matches('input') && ['text','tel'].includes(account.type) &&
            password.matches('input[type=password]') && submit.matches('button,input[type=submit],[role=button]'),
        fields_enabled: enabled(account) && enabled(password) && !account.readOnly && !password.readOnly,
        choices_clear: other.filter(isChoice).every(clear),
        other_inputs_empty: other.every(el => isChoice(el) || el.matches('button,fieldset,output') ||
            el.matches('input[type=button],input[type=submit],input[type=reset]') ||
            (el.matches('input,textarea') && el.value === '')),
        submit_ready: before || (enabled(submit) && account.validity.valid && password.validity.valid)
    };
}"""


def control_checks(page, account, password, submit, before_fill):
    handles = []
    try:
        for field in (account, password, submit):
            handles.append(field.element_handle(timeout=1500))
        return page.evaluate(_CONTROLS, [*handles, before_fill])
    finally:
        for handle in handles:
            handle.dispose()


def failed_form_checks(page, origin, relay, account, password, submit, *, before_fill=True):
    """Collect only failed names. Exceptions, URLs and field contents stay private."""
    failed = []

    def check(name, probe):
        try:
            passed = probe() is True
        except Exception:
            passed = False
        if not passed:
            failed.append(name)

    check("safe_login_location", lambda: safe_login_location(origin, page.url))
    check("single_page", lambda: len(page.context.pages) == 1)
    check("single_frame", lambda: len(page.frames) == 1)
    check("headless", lambda: page.evaluate("() => navigator.userAgent.includes('HeadlessChrome/')"))
    check("offline", lambda: page.evaluate("() => navigator.onLine === false"))
    check("no_challenge", lambda: page.locator(
        'input[autocomplete="one-time-code"]:visible,input[placeholder*="验证码"]:visible,'
        'iframe[src*="captcha"]:visible').count() == 0)
    for name, locator in (("account", account), ("password", password), ("submit", submit)):
        check("unique_" + name, lambda: locator.count() == 1)
        check(name + "_visible", locator.is_visible)
    check("account_editable", account.is_editable)
    check("password_editable", password.is_editable)
    check("password_type", lambda: password.get_attribute("type") == "password")
    if before_fill:
        check("account_empty", lambda: account.evaluate("el => el.value === ''"))
        check("password_empty", lambda: password.evaluate("el => el.value === ''"))
    try:
        controls = control_checks(page, account, password, submit, before_fill)
    except Exception:
        failed.append("form_controls")
    else:
        for name in CONTROL_FLAGS:
            check(name, lambda: controls.get(name))
    check("relay_safe", lambda: relay.bad is False)
    check("no_other_writes", lambda: relay.count["deniedWrites"] == 0)
    check("public_key_limit", lambda: 0 <= relay.count["init"] <= 1)
    return failed
