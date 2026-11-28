import json
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from realcount.x_api import HTTPS, LiveError, Response, XClient, XError


def test_wire_reads_fixed_origin_and_checks_matching_acknowledgement():
    connection = Mock()
    response = Mock(status=200, headers={})
    response.read.return_value = b'{"data":{"blocking":true}}'
    connection.getresponse.return_value = response
    factory = Mock(return_value=connection)
    client = XClient("fixture", HTTPS(factory))
    client.change("101", "202", block=True)
    factory.assert_called_once_with("api.x.com", timeout=15)
    method, path = connection.request.call_args.args[:2]
    assert (method, path) == ("POST", "/2/users/101/blocking")
    assert connection.request.call_args.kwargs["body"] == b'{"target_user_id":"202"}'
    with pytest.raises(XError, match="ambiguous"):
        client.change("101", "202", block=False)
    assert connection.request.call_args.args[:2] == ("DELETE", "/2/users/101/blocking/202")

def encoded(body, status=200):
    return Response(status, {}, json.dumps(body).encode())


@pytest.mark.parametrize("constant", [b"NaN", b"Infinity", b"-Infinity"])
@pytest.mark.parametrize("block", [True, False])
def test_invalid_json_number_in_nested_acknowledgement(constant, block):
    flag = b"true" if block else b"false"
    raw = b'{"data":{"blocking":' + flag + b'},"extra":[{"number":' + constant + b'}]}'
    client = XClient("fixture", lambda *args: Response(200, {}, raw))
    with pytest.raises(XError, match="ambiguous"):
        client.change("101", "202", block=block)


def test_valid_json_numbers_and_literal_strings_in_extension():
    raw = b'{"data":{"blocking":true},"extra":[0,-2.5,1e10,"Infinity","NaN"]}'
    XClient("fixture", lambda *args: Response(200, {}, raw)).change("101", "202", block=True)


@pytest.mark.parametrize("envelope", [
    {"data": [], "meta": {"result_count": True}},
    {"meta": {"result_count": 1}},
    {"meta": {"result_count": 0, "next_token": ""}},
    {"meta": {"result_count": 0}, "errors": [{"detail": "private"}]},
    {"meta": {"result_count": 0, "partial": True}},
    {"meta": {"result_count": 0, "owner_id": "999"}},
    {"meta": {"result_count": 1}, "data": [{"id": "1", "verified": "false"}]},
])
def test_list_fails_closed_on_incomplete_partial_and_mixed_owner(envelope):
    client = XClient("fixture", lambda *args: encoded(envelope))
    with pytest.raises(LiveError):
        client.page("101", "followers", 10)


def test_query_serialization_empty_page_and_private_errors():
    calls = []
    def send(method, path, headers, body):
        calls.append(path)
        return encoded({"meta": {"result_count": 0}})
    client = XClient("fixture", send)
    assert client.page("101", "followers", 10, "literal&cursor") == ([], None)
    path = urlsplit(calls[0])
    assert path.path == "/2/users/101/followers"
    assert parse_qs(path.query) == {"max_results": ["10"], "pagination_token": ["literal&cursor"],
                                    "user.fields": ["verified,protected"]}
    def disconnected(*args):
        raise OSError("private fixture string")
    with pytest.raises(XError) as issue:
        XClient("fixture", disconnected).identity("101")
    assert "private fixture string" not in str(issue.value)


def test_no_redirect_or_retry_and_reject_duplicate_write_flag():
    conn = Mock()
    conn.getresponse.return_value = Mock(status=302, headers={"Location": "https://elsewhere.invalid"})
    with pytest.raises(XError, match="302"):
        XClient("fixture", HTTPS(lambda *a,**k: conn)).identity("101")
    assert conn.request.call_count == 1
    with pytest.raises(XError, match="ambiguous"):
        XClient("fixture", lambda *args: Response(200, {}, b'{"data":{"blocking":true,"blocking":false}}')
                ).change("101", "202", block=False)

def test_http_date_cooldown_and_partial_write_acknowledgement():
    denied = Response(429, {"Retry-After": "Thu, 01 Jan 1970 00:10:00 GMT"}, b"")
    with pytest.raises(XError) as error:
        XClient("fixture", lambda *args: denied).identity("101")
    assert error.value.reset == 600
    with pytest.raises(XError):
        XClient("fixture", lambda *args: encoded({"partial": True, "data": {"blocking": True}})).change(
            "101", "202", block=True)
