from unittest.mock import Mock

import pytest

from core.http_client import HttpClient
from tests.tec_readonly import BASE, restrict_client


@pytest.mark.parametrize("method,path", [
    ("POST", "/admin-api/ops/model/edit"),
    ("POST", "/admin-api/portal/home/company/verify-code"),
    ("GET", "/admin-api/ops/company/page/../edit"),
    ("POST", "/admin-api/enterprise/chat/completions"),
    ("GET", "https://example.invalid/admin-api/ops/company/page"),
])
def test_block_before_transport(method, path):
    client = HttpClient(BASE)
    transport = client.session.request = Mock()
    restrict_client(client)
    with pytest.raises(ValueError):
        client.request(method, path)
    transport.assert_not_called()


def test_no_redirect():
    client = HttpClient(BASE)
    transport = client.session.request = Mock()
    restrict_client(client)
    client.request("GET", "/admin-api/ops/company/page", allow_redirects=True)
    assert transport.call_args.kwargs["allow_redirects"] is False
