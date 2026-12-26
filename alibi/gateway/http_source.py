"""Evidence over HTTP. It can only send GET requests, and only to the address given on the command line.

The address answers with a list of files, ``{"files": [...], "snapshot": "alert-3"}``, and serves each of them below
itself. With a snapshot name, everything after the list is read from that frozen copy, so the evidence can't change
while Alibi works.
"""

from __future__ import annotations

import http.client
import json
import re
from pathlib import PurePosixPath
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from alibi.gateway.adapter import MAX_FILE_BYTES, AccessDenied

TIMEOUT = 15
MAX_FILES = 2000
MAX_INDEX_BYTES = 1_000_000
LOOPBACK = ("127.0.0.1", "localhost", "::1")
_SNAPSHOT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


class SourceUnavailable(OSError):
    """The evidence address did not answer as expected."""


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args: Any) -> None:
        return None  # the evidence comes from the address a person gave, and from nowhere else


class HttpAdapter:
    def __init__(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.query or parts.fragment:
            raise ValueError("give a plain http or https address, without a user name or a query")
        handlers: list[Any] = [_NoRedirects()]
        if parts.hostname in LOOPBACK:
            handlers.append(ProxyHandler({}))
        self._opener = build_opener(*handlers)
        self._base = url.rstrip("/")
        self._cache: dict[str, tuple[bytes, bool]] = {}
        listing = self._listing()
        snapshot = listing.get("snapshot")
        if snapshot is not None:
            if not isinstance(snapshot, str) or not _SNAPSHOT.match(snapshot):
                raise SourceUnavailable("the evidence address sent an invalid snapshot name")
            self._base += f"/{snapshot}"
            listing = self._listing()
        self.simulated = listing.get("simulated") is True
        self._files, self._refused = self._sort(listing.get("files"))
        self.name = snapshot or PurePosixPath(urlsplit(self._base).path).name or parts.hostname

    @property
    def url(self) -> str:
        return self._base

    def list(self) -> tuple[list[str], list[str]]:
        return list(self._files), list(self._refused)

    def read_bytes(self, relpath: str) -> tuple[bytes, bool]:
        if relpath not in self._files:
            raise AccessDenied(f"not in the list of evidence files: {relpath}")
        if relpath not in self._cache:
            data = self._get(f"{self._base}/{quote(relpath)}", MAX_FILE_BYTES + 1)
            self._cache[relpath] = data[:MAX_FILE_BYTES], len(data) > MAX_FILE_BYTES
        return self._cache[relpath]

    def _listing(self) -> dict[str, Any]:
        try:
            data = json.loads(self._get(f"{self._base}/", MAX_INDEX_BYTES))
        except ValueError as exc:
            raise SourceUnavailable("the evidence address did not send a list of files") from exc
        if not isinstance(data, dict):
            raise SourceUnavailable("the evidence address did not send a list of files")
        return data

    def _sort(self, names: Any) -> tuple[list[str], list[str]]:
        if not isinstance(names, list):
            raise SourceUnavailable("the evidence address did not send a list of files")
        good, refused = [], []
        for name in names[:MAX_FILES]:
            pure = PurePosixPath(str(name))
            if (
                not isinstance(name, str)
                or not name
                or "\\" in name
                or "\x00" in name
                or pure.is_absolute()
                or ".." in pure.parts
            ):
                refused.append(f"{str(name)[:200]}: not a path inside the evidence")
            else:
                good.append(name)
        if len(names) > MAX_FILES:
            refused.append(f"{len(names) - MAX_FILES} more files: over the limit of {MAX_FILES}")
        return sorted(set(good)), refused

    def _get(self, url: str, limit: int) -> bytes:
        request = Request(url, headers={"User-Agent": "alibi", "Accept": "*/*"}, method="GET")
        try:
            with self._opener.open(request, timeout=TIMEOUT) as reply:
                return bytes(reply.read(limit))
        except HTTPError as exc:
            raise SourceUnavailable(f"the evidence address answered {exc.code}") from exc
        except (URLError, http.client.HTTPException, TimeoutError) as exc:
            raise SourceUnavailable(f"the evidence address can't be reached: {exc}") from exc
