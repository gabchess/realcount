"""Bounded X API v2 requests using a supplied OAuth 2.0 user access token."""

from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import http.client
import json
import re
from urllib.parse import urlencode


MAX_BODY = 4_194_304


class LiveError(ValueError):
    """An operator-facing refusal safe to print."""


class XError(LiveError):
    def __init__(self, message, status=None, reset=0, retry_after=0):
        super().__init__(message)
        self.status = status
        self.reset = reset
        self.retry_after = retry_after


def user_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value):
        raise LiveError("Expected a positive numeric X user ID (up to 19 digits).")
    return value


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict
    body: bytes


def _chunked_body(stream):
    # HTTPResponse.read() tolerates EOF in trailers and skips the delimiter after chunk data.
    # Accept plain chunks with an empty trailer section; other framing is unsupported.
    body = bytearray()
    while True:
        line = stream.readline(128)
        if not re.fullmatch(rb"[0-9a-fA-F]+\r\n", line):
            raise XError("Invalid chunk header.")
        size = int(line, 16)
        if len(body) + size > MAX_BODY:
            raise XError("X response exceeds the size limit.")
        chunk = stream.read(size)
        if len(chunk) != size or stream.read(2) != b"\r\n":
            raise XError("Incomplete chunked response.")
        if size == 0:
            return bytes(body)
        body.extend(chunk)


def _complete_body(reply):
    lengths = reply.headers.get_all("Content-Length", [])
    encodings = reply.headers.get_all("Transfer-Encoding", [])
    if not reply.headers.defects:
        if not lengths and [value.lower() for value in encodings] == ["chunked"]:
            return _chunked_body(reply.fp)
        if not encodings and len(lengths) == 1 and re.fullmatch(r"[0-9]+", lengths[0]):
            size = int(lengths[0])
            if size <= MAX_BODY:
                body = reply.read(size)
                if len(body) == size:
                    return body
    raise XError("Incomplete or unsupported X response framing.")


class HTTPS:
    """One connection, one request. http.client does not follow redirects or retry."""
    def __init__(self, connection=http.client.HTTPSConnection):
        self.connection = connection

    def __call__(self, method, path, headers, body):
        conn = self.connection("api.x.com", timeout=15)
        try:
            conn.request(method, path, headers=headers, body=body)
            result = conn.getresponse()
            try:
                # Error status and cooldown take effect without reading the body.
                raw = _complete_body(result) if result.status == 200 else b""
                return Response(result.status, dict(result.headers.items()), raw)
            finally:
                result.close()
        finally:
            conn.close()


def _seconds(value):
    return int(value) if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value) else 0


def _http_date(value):
    if not isinstance(value, str) or len(value) > 100:
        return 0
    try:
        date = parsedate_to_datetime(value)
        return max(0, int(date.timestamp())) if date.tzinfo else 0
    except (ValueError, OverflowError, OSError):
        return 0


def _unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError
    return value


def _reject_constant(value):
    raise ValueError("Invalid JSON number")


class XClient:
    def __init__(self, token, transport=None):
        if not isinstance(token, str) or not token or not token.isascii() or not token.isprintable() or " " in token:
            raise LiveError("Supply the required OAuth 2.0 user token.")
        self.token = token
        self.transport = transport if transport is not None else HTTPS()

    def _request(self, method, path, payload=None):
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, separators=(",", ":")).encode()
        try:
            reply = self.transport(method, path, headers, body)
        except Exception:
            raise XError("X request outcome is unknown (transport failure).") from None
        if reply.status != 200:
            headers = {k.lower(): v for k, v in reply.headers.items()}
            retry = headers.get("retry-after")
            raise XError(f"X returned HTTP {reply.status}.", reply.status,
                         max(_seconds(headers.get("x-rate-limit-reset")), _http_date(retry)), _seconds(retry))
        try:
            if len(reply.body) > MAX_BODY:
                raise ValueError
            data = json.loads(reply.body, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
            if not isinstance(data, dict) or data.get("errors", []) != []:
                raise ValueError
            meta = data.get("meta", {})
            if not isinstance(meta, dict) or any(
                part.get(flag, False) is not False for part in (data, meta) for flag in ("partial", "truncated")
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            raise XError("X returned an incomplete or ambiguous response.") from None
        return data

    def identity(self, expected):
        user_id(expected)
        data = self._request("GET", "/2/users/me").get("data")
        if not isinstance(data, dict) or data.get("id") != expected:
            raise LiveError("Authenticated user ID does not match the expected owner.")

    def page(self, owner, kind, size, cursor=None):
        if kind not in ("followers", "following", "blocking") or type(size) is not int or not 1 <= size <= 1000:
            raise LiveError("Invalid X list or page size.")
        params = {"max_results": size}
        if kind == "followers":
            params["user.fields"] = "verified,protected"
        if cursor is not None:
            params["pagination_token"] = cursor
        body = self._request("GET", f"/2/users/{user_id(owner)}/{kind}?" + urlencode(params))
        meta = body.get("meta")
        rows = body.get("data", [])
        if (not isinstance(meta, dict) or not isinstance(rows, list)
                or type(meta.get("result_count")) is not int or meta["result_count"] != len(rows)
                or len(rows) > size
                or any(part.get(key, owner) != owner for part in (meta, body)
                       for key in ("owner_id", "source_user_id"))):
            raise XError("Incomplete X list page.")
        next_token = meta.get("next_token")
        if "next_token" in meta and (not isinstance(next_token, str) or not 1 <= len(next_token) <= 4096):
            raise XError("Invalid X continuation.")
        observed = []
        for row in rows:
            if not isinstance(row, dict):
                raise XError("Invalid X user on list page.")
            try:
                uid = user_id(row.get("id"))
            except LiveError:
                raise XError("Invalid X user on list page.") from None
            facts = {"id": uid}
            if kind == "followers":
                handle = row.get("username")
                if handle is not None and (not isinstance(handle, str) or not handle.isprintable() or len(handle) > 256):
                    raise XError("Invalid X username on follower page.")
                facts["username"] = handle
                for key in ("verified", "protected"):
                    value = row.get(key)
                    if value is not None and type(value) is not bool:
                        raise XError("Invalid X safeguard on follower page.")
                    facts[key] = value
            observed.append(facts)
        return observed, next_token

    def change(self, owner, target, *, block):
        path = f"/2/users/{user_id(owner)}/blocking"
        target = user_id(target)
        result = (self._request("POST", path, {"target_user_id": target}) if block
                  else self._request("DELETE", path + "/" + target))
        data = result.get("data")
        if (not isinstance(data, dict) or data.get("blocking") is not block
                or data.get("target_user_id", target) != target or data.get("source_user_id", owner) != owner):
            raise XError("X write acknowledgement was ambiguous.")
