"""Fetch a published CSV feed (stock feeds WP-15; copy of costing.service.feed_fetch, which can
move here once the costing refactor lands) safely. Feed URLs are untrusted input (AGENTS
rule 8, SSRF): HTTPS only, no credentials in the URL, every resolved address must be a public
(global) one, redirects are refused, 10 s timeout, 1 MB cap. The body is data, never code.
ponytail: the resolve-then-connect check leaves a DNS-rebinding window; pin the resolved
address in the connection if feeds ever reach internal networks."""

import ipaddress
import socket
import urllib.request
from urllib.parse import urlsplit

from app.errors import AppError

MAX_BYTES = 1_000_000


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)  # every hop must be public https, like the first address
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise AppError(
            422, "FEED_URL_INVALID", "Use an https:// address without a user name or password."
        )
    if parts.port not in (None, 443):
        raise AppError(422, "FEED_URL_INVALID", "Only the standard https port is allowed.")
    try:
        addresses = {
            info[4][0] for info in socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
        }
    except OSError:
        raise AppError(422, "FEED_UNREACHABLE", "The feed host could not be found.") from None
    if not addresses or any(not ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise AppError(422, "FEED_URL_BLOCKED", "The feed must be on the public internet.")
    return url


def fetch(url: str) -> str:
    check_url(url)
    opener = urllib.request.build_opener(_CheckedRedirect)
    request = urllib.request.Request(
        url, headers={"User-Agent": "rci-feed/1", "Accept": "text/csv"}
    )
    try:
        with opener.open(request, timeout=10) as response:
            data = response.read(MAX_BYTES + 1)
    except AppError:
        raise
    except Exception:  # provider errors may carry sensitive detail; never echo them
        raise AppError(422, "FEED_UNREACHABLE", "The feed could not be downloaded.") from None
    if len(data) > MAX_BYTES:
        raise AppError(422, "IMPORT_TOO_LARGE", "Feeds up to 1 MB are accepted.")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise AppError(422, "FEED_NOT_CSV", "The feed is not UTF-8 CSV text.") from None
