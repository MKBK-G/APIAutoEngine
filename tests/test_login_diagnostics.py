"""Offline only. Run with python -B -S -m unittest tests.test_login_diagnostics."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from keywords.login_diagnostics import login_code
from core.form_guard import CONTROL_FLAGS, control_checks, failed_form_checks, safe_login_location


def check_local_dom(page):
    """Opt-in DOM regression on a new, offline blank page. No navigation or submission."""
    assert page.url == "about:blank"
    assert page.evaluate("() => !navigator.onLine && navigator.userAgent.includes('HeadlessChrome/')")
    cases = (
        ('<input type=checkbox><input type=radio>', set()),
        ('<input type=checkbox checked disabled>', set()),
        ('<input type=checkbox checked>', {"choices_clear"}),
        ('<input type=radio checked>', {"choices_clear"}),
        ('<select><option selected></option></select>', set()),
        ('<select><option selected>unit</option></select>', {"choices_clear"}),
        ('<select disabled><option selected>unit</option></select>', set()),
        ('<input type=hidden value=unit>', {"other_inputs_empty"}),
        ('<input disabled value=unit>', {"other_inputs_empty"}),
        ('<textarea>unit</textarea>', {"other_inputs_empty"}),
        ('<input form=separate value=unit>', set()),
    )
    for extra, errors in cases:
        page.set_content('<form id=separate></form><form id=login><input id=a type=tel>'
                         '<input id=p type=password><button id=b>unit</button>' + extra + '</form>')
        fields = [page.locator(selector) for selector in ("#a", "#p", "#b")]
        result = control_checks(page, *fields, before_fill=True)
        assert set(result) == set(CONTROL_FLAGS)
        assert {key for key, value in result.items() if value is not True} == errors
    page.locator("#b").evaluate("el => el.disabled=true")
    assert not control_checks(page, *fields, before_fill=False)["submit_ready"]
    page.locator("#a").evaluate("el => el.readOnly=true")
    assert not control_checks(page, *fields, before_fill=True)["fields_enabled"]
    page.locator("#p").evaluate("el => el.setAttribute('form', 'separate')")
    assert not control_checks(page, *fields, before_fill=True)["same_form"]
    return len(cases) + 3
from core.live import record_login_code


class CodeTest(unittest.TestCase):
    def test_wire_types_and_strict_login_gate(self):
        for payload, category, wire_type in (
            ({}, "missing", "absent"),
            (None, "invalid_body", "absent"),
            ({"code": None}, "null", "null"),
            ({"code": ""}, "empty_text", "string"),
            ({"code": 200}, "integer_200", "integer"),
            ({"code": "200"}, "text_200", "string"),
            ({"code": " 200 "}, "other", "string"),
            ({"code": 0}, "other_integer", "integer"),
            ({"code": -100001}, "other_integer", "integer"),
            ({"code": 200.0}, "other", "number"),
            ({"code": True}, "other", "boolean"),
            ({"code": []}, "other", "array"),
            ({"code": {}}, "other", "object"),
        ):
            with self.subTest(category=category, wire_type=wire_type):
                expected = {"codeClass": category, "codeType": wire_type}
                self.assertEqual(login_code(payload), expected)
                row = {}
                if category == "integer_200":
                    record_login_code(row, payload)
                else:
                    with self.assertRaises(AssertionError):
                        record_login_code(row, payload)
                self.assertEqual(row, expected)

    def test_no_values_on_failure(self):
        row = {}
        with self.assertRaises(AssertionError) as error:
            record_login_code(row, {"code": "unit-sentinel", "msg": "unit-sentinel"})
        self.assertNotIn("unit-sentinel", str(error.exception))
        self.assertEqual(row, {"codeClass": "other", "codeType": "string"})


class LocationTest(unittest.TestCase):
    def test_only_recognized_local_navigation(self):
        origin = "https://unit.invalid"
        login = origin + "/model-hub-admin/login"
        for suffix in ("", "?redirect=/model-hub-admin/",
                       "?redirect=%2Fmodel-hub-admin%2Fnavigation%2Fworkbench"):
            self.assertTrue(safe_login_location(origin, login + suffix))

    def test_fail_closed_on_ambiguous_or_external_target(self):
        origin = "https://unit.invalid"
        login = origin + "/model-hub-admin/login"
        for suffix in ("?", "#", "#other", "?unknown", "?redirect=",
                       "?redirect=//other.invalid", "?redirect=https://other.invalid",
                       "?redirect=/model-hub-admin/../other",
                       "?redirect=%252Fmodel-hub-admin%252F",
                       "?redirect=/model-hub-admin/%3Funknown",
                       "?redirect=/model-hub-admin/&redirect=/model-hub-admin/",
                       "?redirect=/model-hub-admin/&", "?redirect=/model-hub-admin/\n"):
            self.assertFalse(safe_login_location(origin, login + suffix))
        for url in ("https://unit.invalid.evil.invalid/model-hub-admin/login",
                    "http://unit.invalid/model-hub-admin/login",
                    origin + "/other", origin + "/model-hub-admin/login/"):
            self.assertFalse(safe_login_location(origin, url))


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.origin = "https://unit.invalid"
        self.page = Mock()
        self.page.url = self.origin + "/model-hub-admin/login"
        self.page.context.pages = [self.page]
        self.page.frames = [object()]
        self.page.evaluate.return_value = True
        self.page.locator.return_value.count.return_value = 0
        self.user, self.secret, self.submit = Mock(), Mock(), Mock()
        for field in self.user, self.secret, self.submit:
            field.count.return_value = 1
            field.is_visible.return_value = True
            field.evaluate.return_value = True
            field.is_editable.return_value = True
        self.secret.get_attribute.return_value = "password"
        self.controls = dict.fromkeys(CONTROL_FLAGS, True)
        self.page.evaluate.side_effect = lambda expr, *args: self.controls if args else True
        self.relay = SimpleNamespace(bad=False, count={"deniedWrites": 0, "init": 1})

    def failed(self, **kwargs):
        return failed_form_checks(self.page, self.origin, self.relay, self.user,
                                  self.secret, self.submit, **kwargs)

    def test_positive_no_browser_actions(self):
        self.assertEqual(self.failed(), [])
        self.user.fill.assert_not_called()
        self.submit.click.assert_not_called()

    def test_failures_are_independent_and_sanitized(self):
        self.page.context.pages.append(object())
        self.secret.get_attribute.return_value = "text"
        self.user.evaluate.side_effect = RuntimeError("unit-sentinel")
        self.relay.count.update(deniedWrites=1, init=2)
        self.assertCountEqual(self.failed(), ["single_page", "password_type", "account_empty",
                                              "no_other_writes", "public_key_limit"])

    def test_isolation_and_challenge_stop_submission(self):
        self.relay.bad = True
        self.page.frames.append(object())
        self.page.locator.return_value.count.return_value = 1
        self.page.evaluate.side_effect = lambda expr, *args: self.controls if args else False
        self.assertCountEqual(self.failed(), ["relay_safe", "single_frame", "no_challenge",
                                              "headless", "offline"])
        self.assertIn("offline", self.failed(before_fill=False))
        self.submit.click.assert_not_called()

    def test_exact_location_and_field_scope(self):
        self.page.url += "?unit"
        self.controls["choices_clear"] = False
        self.assertCountEqual(self.failed(), ["safe_login_location", "choices_clear"])
        self.page.url = self.origin + "/other"
        self.assertCountEqual(self.failed(before_fill=False), ["safe_login_location", "choices_clear"])

    def test_controls_must_be_checked_before_and_after_fill(self):
        for field in CONTROL_FLAGS:
            self.controls[field] = False
            self.assertEqual(self.failed(), [field])
            self.assertEqual(self.failed(before_fill=False), [field])
            self.controls[field] = True
        self.page.evaluate.side_effect = lambda expr, *args: {} if args else True
        self.assertCountEqual(self.failed(), CONTROL_FLAGS)

    def test_each_input_and_submit(self):
        self.secret.evaluate.return_value = False
        self.submit.count.return_value = 2
        self.user.is_editable.return_value = False
        self.assertCountEqual(self.failed(), ["password_empty", "unique_submit", "account_editable"])
        self.assertNotIn("password_empty", self.failed(before_fill=False))
