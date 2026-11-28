"""Tiny HTTP helper (stdlib only, honours proxy environment variables)."""
from __future__ import annotations

import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = "bezel-builder (+https://github.com/divinegigas/bezel-)"
TIMEOUT = 60


class DownloadError(RuntimeError):
    pass


# System CA bundles (Fedora/RHEL, Debian/Ubuntu/Arch, others). Loaded *in addition* to Python's default
# store: the AppImage's bundled Python only knows its own Mozilla bundle, which misses locally trusted
# CAs (corporate proxies, self-hosted mirrors).
SYSTEM_CA_FILES = ("/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/certs/ca-certificates.crt",
                   "/etc/ssl/cert.pem", "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem")
_ctx: ssl.SSLContext | None = None


def ssl_context() -> ssl.SSLContext:
    global _ctx
    if _ctx is None:
        ctx = ssl.create_default_context()
        for f in SYSTEM_CA_FILES:
            if os.path.isfile(f):
                try:
                    ctx.load_verify_locations(cafile=f)
                except (ssl.SSLError, OSError):
                    pass
        _ctx = ctx
    return _ctx


def urlopen(req, timeout: float = TIMEOUT):
    return urllib.request.urlopen(req, timeout=timeout, context=ssl_context())


def _request(url: str, accept: str | None = None) -> urllib.request.Request:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    token = os.environ.get("GITHUB_TOKEN")
    if token and urllib.parse.urlparse(url).hostname == "api.github.com":
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)


def get_bytes(url: str, accept: str | None = None, retries: int = 3) -> bytes:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            with urlopen(_request(url, accept)) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                raise DownloadError(f"HTTP {e.code} for {url}") from e
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise DownloadError(f"failed to download {url}: {last}")


def download(url: str, dest: Path) -> Path:
    """Download atomically: write to a temp file next to ``dest`` then rename."""
    data = get_bytes(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{dest.name}.{os.getpid()}-{threading.get_ident()}.part")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    return dest


def raw_github_url(owner: str, repo: str, branch: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/" + urllib.parse.quote(path)
