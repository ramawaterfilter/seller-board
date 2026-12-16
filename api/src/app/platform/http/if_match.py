"""If-Match on revisioned writes (spec §6.3 / §7.4). Every write that takes a `revision` (JSON body
field, or `?revision=` on a body-less DELETE) also accepts `If-Match: "rev-N"`: the header value is
put where the route already reads it, so a stale revision still answers 409 REVISION_CONFLICT from
the route. A body or query revision that disagrees with the header is a 400 VALIDATION_ERROR."""

import json
import re
from urllib.parse import parse_qsl, urlencode
from uuid import uuid4

WRITES = {"POST", "PUT", "PATCH", "DELETE"}
TAG = re.compile(rb'\s*(?:W/)?"?(?:rev-)?(\d{1,9})"?\s*')


class IfMatchMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        header = None
        if scope["type"] == "http" and scope["method"] in WRITES:
            header = dict(scope["headers"]).get(b"if-match")
        if header is None:
            return await self.app(scope, receive, send)
        match = TAG.fullmatch(header)
        if not match:
            return await _reject(scope, send, 'If-Match must look like "rev-3".')
        revision = int(match[1])
        body, more = b"", True
        while more:
            message = await receive()
            body += message.get("body", b"")
            more = message.get("more_body", False)
        if body:
            try:
                data = json.loads(body)
            except ValueError:
                data = None  # not JSON: the route reports its own validation error
            if isinstance(data, dict):
                if data.get("revision", revision) != revision:
                    return await _reject(scope, send, "The revision and If-Match disagree.")
                body = json.dumps({**data, "revision": revision}).encode()
        else:
            query = dict(parse_qsl(scope["query_string"].decode()))
            if query.get("revision", str(revision)) != str(revision):
                return await _reject(scope, send, "The revision and If-Match disagree.")
            query["revision"] = str(revision)
            scope = {**scope, "query_string": urlencode(query).encode()}
        headers = [(k, v) for k, v in scope["headers"] if k != b"content-length"]
        scope = {**scope, "headers": [*headers, (b"content-length", str(len(body)).encode())]}
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        return await self.app(scope, replay, send)


async def _reject(scope, send, message: str) -> None:
    trace = scope.get("state", {}).get("trace_id") or uuid4().hex
    payload = json.dumps(
        {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": message,
                "details": {"fields": {"If-Match": message}},
                "trace_id": trace,
            }
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 400,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
                (b"x-trace-id", trace.encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload})
