"""Seam 2: karakeep_core's thin Karakeep HTTP client, against the fake Karakeep."""
from __future__ import annotations

import socket
import time

import pytest

from conftest import fixture


@pytest.fixture
def core(host):
    return host.registry.get("karakeep_core").server_module


def test_get_json_sends_bearer_key_and_returns_the_body(core, fake_karakeep):
    client = core.KarakeepClient(fake_karakeep.base_url, "good-key")
    body = client.get_json("/bookmarks", {"limit": 1, "includeContent": "false"})
    assert body == fixture("GET_bookmarks_page1")
    req = fake_karakeep.requests[-1]
    assert req["path"] == "/api/v1/bookmarks"
    assert req["query"] == {"limit": "1", "includeContent": "false"}
    assert req["auth"] == "Bearer good-key"
    assert req["user_agent"].startswith("tesserae/")


@pytest.mark.parametrize("suffix", ["", "/", "/api/v1", "/api/v1/", "/api", "/api/"])
def test_base_url_with_or_without_slash_or_api_path_works(core, fake_karakeep, suffix):
    core.KarakeepClient(fake_karakeep.base_url + suffix, "good-key").get_json("/bookmarks")
    assert fake_karakeep.requests[-1]["path"] == "/api/v1/bookmarks"


def _error(core, base_url, key="good-key", path="/bookmarks", timeout=4.0):
    with pytest.raises(core.KarakeepError) as exc:
        core.KarakeepClient(base_url, key, timeout=timeout).get_json(path)
    return exc.value


def test_rejected_key_is_unauthorized(core, fake_karakeep):
    assert _error(core, fake_karakeep.base_url, key="bad").kind == "unauthorized"


def test_missing_scope_is_forbidden_and_names_the_scope(core, fake_karakeep):
    fake_karakeep.route("/api/v1/feeds", status=403, text="API key is missing required scope: feeds:read")
    err = _error(core, fake_karakeep.base_url, path="/feeds")
    assert err.kind == "forbidden"
    assert err.status == 403
    assert "feeds:read" in err.message


def test_unknown_resource_is_not_found(core, fake_karakeep):
    fake_karakeep.route("/api/v1/lists/gone/bookmarks", status=404, text="List not found")
    err = _error(core, fake_karakeep.base_url, path="/lists/gone/bookmarks")
    assert (err.kind, err.status) == ("not_found", 404)


def test_server_error_and_non_json_are_other(core, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks/search", status=500, text="Internal server error")
    assert _error(core, fake_karakeep.base_url, path="/bookmarks/search").kind == "other"
    fake_karakeep.route("/api/v1/bookmarks", text="<html>login</html>")
    assert _error(core, fake_karakeep.base_url).kind == "other"


def test_connection_refused_is_unreachable(core):
    with socket.socket() as s:  # grab a free port, then close it
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert _error(core, f"http://127.0.0.1:{port}").kind == "unreachable"


def test_slow_server_is_unreachable_within_the_timeout(core, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks", {"bookmarks": [], "nextCursor": None}, delay=2.0)
    start = time.monotonic()
    err = _error(core, fake_karakeep.base_url, timeout=0.5)
    assert err.kind == "unreachable"
    assert time.monotonic() - start < 1.5


def test_timeout_is_capped_at_four_seconds(core):
    assert core.KarakeepClient("http://x", "k", timeout=30).timeout == 4.0
    assert core.KarakeepClient("http://x", "k").timeout <= 4.0


# Redirects: Karakeep (or its reverse proxy) may redirect, e.g. /assets/{id} to
# S3/R2 or http -> https. The API Key must only ever reach the Instance's own origin.

def test_a_redirect_to_another_host_never_carries_the_api_key(core, fake_karakeep, remote_site):
    remote_site.route("/bucket/asset-1", raw=b"IMG", content_type="image/png")
    fake_karakeep.route("/api/v1/assets/asset-1", status=302, text="",
                        headers={"Location": f"{remote_site.base_url}/bucket/asset-1"})

    body = core.KarakeepClient(fake_karakeep.base_url, "good-key").get_bytes("/assets/asset-1", 1000)

    assert body == b"IMG"
    (req,) = remote_site.requests
    assert req["path"] == "/bucket/asset-1"
    assert req["auth"] is None


def test_a_redirect_within_the_instance_keeps_the_api_key(core, fake_karakeep):
    fake_karakeep.route("/api/v1/old", status=301, text="",
                        headers={"Location": f"{fake_karakeep.base_url}/api/v1/bookmarks"})

    body = core.KarakeepClient(fake_karakeep.base_url, "good-key").get_json("/old")

    assert body == fixture("GET_bookmarks_page1")
    assert [r["auth"] for r in fake_karakeep.requests] == ["Bearer good-key", "Bearer good-key"]


def test_a_redirect_to_a_non_http_scheme_is_refused(core, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks", status=302, text="",
                        headers={"Location": "file:///etc/passwd"})

    err = _error(core, fake_karakeep.base_url)

    assert err.kind in ("other", "unreachable")


def test_a_redirect_to_cloud_metadata_is_refused(core, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks", status=302, text="",
                        headers={"Location": "http://169.254.169.254/latest/meta-data/"})

    err = _error(core, fake_karakeep.base_url)

    assert err.kind in ("other", "unreachable")


def test_oversized_json_response_is_rejected(core, fake_karakeep, monkeypatch):
    monkeypatch.setattr(core, "MAX_JSON_BYTES", 1024)
    fake_karakeep.route("/api/v1/bookmarks", raw=b'{"x":"' + b"a" * 2048 + b'"}', content_type="application/json")

    err = _error(core, fake_karakeep.base_url)

    assert err.kind == "other"


def test_newline_in_api_key_never_leaks_key_in_error_message(core, fake_karakeep):
    err = _error(core, fake_karakeep.base_url, key="secret\r\nvalue")

    assert err.kind == "unreachable"
    assert "secret" not in err.message and "value" not in err.message
