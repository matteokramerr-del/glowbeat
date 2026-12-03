"""Small HTTP helpers (standard library only)."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from . import USER_AGENT, log

_log = log.get("net")


class HttpError(Exception):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status


def get_bytes(url: str, params: dict | None = None, timeout: float = 8.0, max_bytes: int = 8_000_000) -> bytes:
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError("response too large")
            return data
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, url) from None


def get_json(url: str, params: dict | None = None, timeout: float = 8.0):
    return json.loads(get_bytes(url, params, timeout).decode("utf-8", errors="replace"))
