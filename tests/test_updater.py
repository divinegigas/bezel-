import hashlib
import http.server
import json
import os
import threading

import pytest

from bezel_builder import updater

NEW = b"\x7fELF" + b"new appimage" * 1000


@pytest.fixture
def server(tmp_path):
    files = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = files.get(self.path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    name = updater.asset_name()

    def release(version="9.9.9", data=NEW, sha=None, prerelease=False):
        files["/file"] = data
        files["/file.sha256"] = f"{sha or hashlib.sha256(data).hexdigest()}  {name}\n".encode()
        files["/latest"] = json.dumps({
            "tag_name": f"v{version}", "body": "Notes", "html_url": base, "prerelease": prerelease,
            "assets": [{"name": name, "browser_download_url": base + "/file", "size": len(data)},
                       {"name": name + ".sha256", "browser_download_url": base + "/file.sha256", "size": 80}],
        }).encode()
        return base + "/latest"

    old_proxy = {k: os.environ.pop(k, None) for k in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy")}
    os.environ["NO_PROXY"] = "127.0.0.1"
    yield release
    srv.shutdown()
    for k, v in old_proxy.items():
        if v is not None:
            os.environ[k] = v


def test_version_compare():
    assert updater.is_newer("0.2.0", "0.1.0")
    assert updater.is_newer("0.10.0", "0.9.3")
    assert not updater.is_newer("0.1.0", "0.1.0")
    assert not updater.is_newer("v0.0.9", "0.1.0")


def test_check_finds_newer_release(server):
    rel = updater.check(server("9.9.9"))
    assert rel and rel.version == "9.9.9" and rel.sha256_url and rel.notes == "Notes"
    assert updater.check(server("0.0.1")) is None          # older: nothing to do
    assert updater.check(server("9.9.9", prerelease=True)) is None


def test_download_and_install_swaps_file(server, tmp_path):
    target = tmp_path / "Bezel_Builder.AppImage"
    target.write_bytes(b"\x7fELF old")
    os.chmod(target, 0o755)
    rel = updater.check(server("9.9.9"))
    seen = []
    out = updater.download_and_install(rel, target, progress=lambda d, t: seen.append((d, t)))
    assert out == target and target.read_bytes() == NEW
    assert os.access(target, os.X_OK) and seen[-1] == (len(NEW), len(NEW))
    assert [p.name for p in tmp_path.iterdir()] == ["Bezel_Builder.AppImage"]   # no temp files left


def test_checksum_mismatch_keeps_current_version(server, tmp_path):
    target = tmp_path / "Bezel_Builder.AppImage"
    target.write_bytes(b"\x7fELF old")
    rel = updater.check(server("9.9.9", sha="0" * 64))
    with pytest.raises(updater.UpdateError, match="Checksum"):
        updater.download_and_install(rel, target)
    assert target.read_bytes() == b"\x7fELF old"
    assert [p.name for p in tmp_path.iterdir()] == ["Bezel_Builder.AppImage"]


def test_not_an_appimage_refuses(monkeypatch):
    monkeypatch.delenv("APPIMAGE", raising=False)
    rel = updater.Release("9.9.9", "", "", "http://x", 1, None)
    with pytest.raises(updater.UpdateError, match="Not running as an AppImage"):
        updater.download_and_install(rel)
