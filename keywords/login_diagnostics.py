"""Value-free diagnostics for the top-level login business code."""


def login_code(body):
    """Return only fixed labels. No coercion, nested fallback, or raw values."""
    if not isinstance(body, dict):
        return {"codeClass": "invalid_body", "codeType": "absent"}
    if "code" not in body:
        return {"codeClass": "missing", "codeType": "absent"}

    value = body["code"]
    wire_type = {type(None): "null", int: "integer", str: "string", float: "number",
                 bool: "boolean", list: "array", dict: "object"}.get(type(value), "other")
    category = "other"
    if value is None:
        category = "null"
    elif type(value) is int:
        category = "integer_200" if value == 200 else "other_integer"
    elif type(value) is str:
        if value == "200":
            category = "text_200"
        elif value == "":
            category = "empty_text"
    return {"codeClass": category, "codeType": wire_type}
