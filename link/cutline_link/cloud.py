"""Talks to the Cutline site. Only outgoing HTTPS. Never logs tokens or signed links."""
from __future__ import annotations

import http.client
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .errors import CloudError, Offline, Unauthorized

CHUNK = 1024 * 1024
LOCAL = ("localhost", "127.0.0.1")


def check_url(url: object) -> str:
    """HTTPS only, except this computer itself (development)."""
    try:
        parts = urlsplit(url if isinstance(url, str) else "")
        host = parts.hostname
    except ValueError:
        host = None
    if host and not parts.username and (parts.scheme == "https" or (parts.scheme == "http" and host in LOCAL)):
        return url
    raise CloudError("The address must start with https://.")


def server_origin(url: str) -> str:
    parts = urlsplit(check_url(url))
    return f"{parts.scheme}://{parts.netloc}"


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect would send the token, or the video, somewhere we did not check."""

    def redirect_request(self, *args, **kwargs):
        return None


def _opener():
    context = ssl.create_default_context()
    # Python from python.org on a Mac has no certificates until a setup script is run; use the system's.
    if sys.platform == "darwin" and os.path.exists("/etc/ssl/cert.pem"):
        context.load_verify_locations("/etc/ssl/cert.pem")
    return urllib.request.build_opener(_NoRedirects, urllib.request.HTTPSHandler(context=context))


class _Upload:
    """A file that reports how much of it was sent, and lets the person cancel halfway."""

    def __init__(self, file, size, on_bytes):
        self.file, self.size, self.on_bytes, self.sent = file, size, on_bytes, 0

    def read(self, n=-1):
        data = self.file.read(CHUNK if n is None or n < 0 else n)
        self.sent += len(data)
        self.on_bytes(self.sent, self.size)
        return data


def _nothing(*_):
    pass


class Cloud:
    def __init__(self, server: str, token: str | None = None, pause: float = 1.0):
        self.server = server_origin(server)
        self.token = token
        self.pause = pause  # seconds before the first retry; doubles each time
        self.opener = _opener()

    def _check_file(self, url: object) -> None:
        """Files never come from this computer itself, except in development."""
        if urlsplit(check_url(url)).hostname in LOCAL and urlsplit(self.server).hostname not in LOCAL:
            raise CloudError("The address must start with https://.")

    def _retry(self, attempt, tries: int):
        for i in range(tries):
            try:
                return attempt()
            except Offline:
                if i + 1 == tries:
                    raise
                time.sleep(min(30.0, self.pause * 2 ** i))

    def _open(self, request, timeout):
        """Sort failures into: token refused, refused for good, and worth another try."""
        try:
            return self.opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as e:
            with e:
                body = e.read(4096)
            if e.code >= 500 or e.code in (408, 429):
                raise Offline(f"The server answered {e.code}.") from None
            raise CloudError(_message(body) or f"The server answered {e.code}.", e.code) from None
        except (OSError, http.client.HTTPException) as e:  # URLError and timeouts are OSErrors
            raise Offline(f"No connection ({type(e).__name__}).") from None

    def post(self, path: str, body: dict, tries: int = 1, timeout: float = 30) -> dict:
        def attempt():
            headers = {"Content-Type": "application/json", "User-Agent": f"cutline-link/{__version__}"}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            request = urllib.request.Request(f"{self.server}/api/link/{path}", json.dumps(body).encode(), headers,
                                             method="POST")
            try:
                with self._open(request, timeout) as response:
                    data = json.loads(response.read())
            except CloudError as e:
                if e.status == 401:
                    raise Unauthorized() from None
                raise
            except (OSError, http.client.HTTPException, ValueError) as e:
                raise Offline(f"The answer was cut off ({type(e).__name__}).") from None
            if not isinstance(data, dict):
                raise Offline("The answer made no sense.")
            return data
        return self._retry(attempt, tries)

    def download(self, url: str, target: Path, on_bytes=_nothing, tries: int = 4) -> None:
        """To a temporary name first, so a half file is never taken for a whole one."""
        self._check_file(url)
        temp = target.with_name(target.name + ".part")

        def attempt():
            with self._open(urllib.request.Request(url), 60) as response:
                size = int(response.headers.get("Content-Length") or 0)
                done = 0
                with open(temp, "wb") as f:
                    while True:
                        try:
                            data = response.read(CHUNK)
                        except (OSError, http.client.HTTPException) as e:
                            raise Offline(f"The download was cut off ({type(e).__name__}).") from None
                        if not data:
                            break
                        f.write(data)
                        done += len(data)
                        on_bytes(done, size)
            if done == 0 or (size and done != size):
                raise Offline("The download was cut off.")
            os.replace(temp, target)
        try:
            self._retry(attempt, tries)
        finally:
            if temp.exists():
                temp.unlink()

    def upload(self, url: str, content_type: str, source: Path, on_bytes=_nothing, tries: int = 4) -> None:
        self._check_file(url)
        size = source.stat().st_size

        def attempt():
            with open(source, "rb") as f:
                # The link is signed for exactly this Content-Type.
                request = urllib.request.Request(url, _Upload(f, size, on_bytes),
                                                 {"Content-Type": content_type, "Content-Length": str(size)},
                                                 method="PUT")
                with self._open(request, 120) as response:
                    response.read()
        self._retry(attempt, tries)


def _message(body: bytes) -> str | None:
    try:
        text = json.loads(body).get("error")
    except (ValueError, AttributeError):
        return None
    return text[:300] if isinstance(text, str) and text else None
