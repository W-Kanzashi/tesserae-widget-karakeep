"""Seam 1: opt-in row extras — tags, AI summary, favicon and thumbnails (md/lg only).

Thumbnails prefer the stored banner (Karakeep asset, fetched with the API Key), fall
back to the page's remote preview image (no API Key sent there) and are omitted when
neither works or when Pillow is unavailable.
"""
from __future__ import annotations

import base64
import copy
import io
import json
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from conftest import fixture

ROOT = Path(__file__).resolve().parent.parent
BANNER_ID = "4d1c8a7e-2b3f-4e6a-9c5d-0a1b2c3d4e5f"
BANNER_PATH = f"/api/v1/assets/{BANNER_ID}"
EXTRAS = ("show_tags", "show_summary", "show_favicon", "show_thumbnails")
SIZES = {"xs": (180, 180), "sm": (380, 240), "md": (640, 400), "lg": (1200, 800)}


def _image(fmt: str = "PNG", size=(1200, 630), color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


def _decode(data_uri: str) -> Image.Image:
    head, _, b64 = data_uri.partition(",")
    assert head.startswith("data:image/") and head.endswith(";base64")
    return Image.open(io.BytesIO(base64.b64decode(b64)))


def _serve_link(fake_karakeep, remote_site, *, banner=True):
    """One link Bookmark whose og:image and favicon live on ``remote_site``."""
    bm = copy.deepcopy(fixture("GET_bookmarks_page1")["bookmarks"][0])
    bm["content"]["imageUrl"] = f"{remote_site.base_url}/og/zero-cost.png"
    bm["content"]["favicon"] = f"{remote_site.base_url}/favicon.ico"
    if not banner:
        bm["content"].pop("imageAssetId")
    fake_karakeep.route("/api/v1/bookmarks", {"bookmarks": [bm], "nextCursor": None})
    return bm


def _size(name: str) -> dict:
    w, h = SIZES[name]
    return {"cell_w": w, "cell_h": h}


def _paths(server) -> list[str]:
    return [r["path"] for r in server.requests]


# --------------------------------------------------------------------------- options

def test_extras_are_boolean_toggles_off_by_default_under_more_options():
    manifest = json.loads((ROOT / "karakeep_bookmarks" / "plugin.json").read_text(encoding="utf-8"))
    opts = {o["name"]: o for o in manifest["cell_options"]}
    for name in EXTRAS:
        assert opts[name]["type"] == "boolean"
        assert opts[name]["default"] is False
        assert opts[name]["advanced"] is True


def test_default_rows_carry_no_extras_and_fetch_no_images(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({})

    (item,) = out["items"]
    assert not {"tags", "summary", "favicon", "thumbnail"} & set(item)
    assert _paths(fake_karakeep) == ["/api/v1/bookmarks"]
    assert remote_site.requests == []


def test_tags_and_summary_when_enabled(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_tags": True, "show_summary": True})

    link, note = out["items"][0], out["items"][1]
    assert link["tags"] == ["rust", "programming", "performance"]
    assert link["summary"].startswith("A walkthrough of how Rust's zero-cost abstractions")
    assert note["tags"] == ["todo"]
    assert note["summary"] == ""


# --------------------------------------------------------------------------- favicon

def test_favicon_is_inlined_from_the_site_without_the_api_key(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site)
    remote_site.route("/favicon.ico", raw=_image("ICO", (32, 32)), content_type="image/x-icon")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_favicon": True})

    icon = _decode(out["items"][0]["favicon"])
    assert max(icon.size) <= 32
    (req,) = remote_site.requests
    assert req["path"] == "/favicon.ico"
    assert req["auth"] is None


def test_unavailable_favicon_is_omitted(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site)  # remote_site serves nothing: 404
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_favicon": True})

    assert "error" not in out
    assert out["items"][0]["favicon"] == ""


# --------------------------------------------------------------------------- thumbnails

@pytest.mark.parametrize("size", ["md", "lg"])
def test_thumbnail_prefers_the_stored_banner_fetched_with_the_api_key(host, fake_karakeep, remote_site, size):
    _serve_link(fake_karakeep, remote_site)
    fake_karakeep.route(BANNER_PATH, raw=_image("PNG", color=(0, 0, 255)), content_type="image/png")
    remote_site.route("/og/zero-cost.png", raw=_image("PNG", color=(255, 0, 0)), content_type="image/png")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True}, ctx=_size(size))

    thumb = _decode(out["items"][0]["thumbnail"])
    assert thumb.format == "JPEG"
    assert thumb.width <= 200 and thumb.height <= 200  # downscaled from 1200x630
    r, g, b = thumb.convert("RGB").getpixel((thumb.width // 2, thumb.height // 2))
    assert b > 200 and r < 50  # the blue stored banner, not the red og:image
    banner_reqs = [r for r in fake_karakeep.requests if r["path"] == BANNER_PATH]
    assert len(banner_reqs) == 1 and banner_reqs[0]["auth"] == "Bearer good-key"
    assert remote_site.requests == []


def test_thumbnail_falls_back_to_the_remote_preview_image_without_the_api_key(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site)
    fake_karakeep.route(BANNER_PATH, status=403, text="API key is missing required scope: assets:read")
    remote_site.route("/og/zero-cost.png", raw=_image("PNG", color=(255, 0, 0)), content_type="image/png")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})

    r, g, b = _decode(out["items"][0]["thumbnail"]).convert("RGB").getpixel((10, 10))
    assert r > 200 and b < 50
    (req,) = remote_site.requests
    assert req["path"] == "/og/zero-cost.png"
    assert req["auth"] is None


def test_bookmark_without_stored_banner_uses_the_remote_preview_image(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site, banner=False)
    remote_site.route("/og/zero-cost.png", raw=_image("JPEG"), content_type="image/jpeg")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})

    assert out["items"][0]["thumbnail"].startswith("data:image/jpeg;base64,")
    assert not any(p.startswith("/api/v1/assets/") for p in _paths(fake_karakeep))


def test_thumbnail_omitted_when_neither_image_works(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site)
    fake_karakeep.route(BANNER_PATH, status=404, text="Asset not found")
    remote_site.route("/og/zero-cost.png", raw=b"<html>not an image</html>", content_type="text/html")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})

    assert "error" not in out
    assert out["items"][0]["thumbnail"] == ""
    assert out["items"][0]["title"] == "Zero-cost abstractions in practice"


def test_oversized_images_are_not_inlined(host, fake_karakeep, remote_site):
    import os
    _serve_link(fake_karakeep, remote_site, banner=False)
    # Valid noisy PNG over 1 MiB (compresses poorly so raw PNG exceeds IMAGE_MAX_BYTES)
    # vs a valid PNG under 1 MiB as control.
    noisy = Image.frombytes("RGB", (700, 700), os.urandom(700 * 700 * 3))
    buf = io.BytesIO()
    noisy.save(buf, format="PNG")
    big_png = buf.getvalue()
    assert len(big_png) > 1 * 1024 * 1024
    remote_site.route("/og/zero-cost.png", raw=big_png, content_type="image/png")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})
    assert out["items"][0]["thumbnail"] == ""

    # Control: valid PNG under 1 MiB is inlined.
    small_png = _image("PNG", size=(400, 300))
    assert len(small_png) < 1 * 1024 * 1024
    remote_site.route("/og/zero-cost.png", raw=small_png, content_type="image/png")
    out2 = host.fetch({"show_thumbnails": True})
    assert out2["items"][0]["thumbnail"].startswith("data:image/jpeg;base64,")


def test_remote_images_use_net_guard_and_treat_blocked_url_as_no_image(
        host, fake_karakeep, remote_site, monkeypatch):
    import app.net_guard as net_guard

    _serve_link(fake_karakeep, remote_site, banner=False)
    seen: list[dict] = []

    def fake_fetch_bytes(url, *, headers=None, timeout=None, max_bytes=None, allow_local=False):
        seen.append({"url": url, "headers": headers, "timeout": timeout,
                     "max_bytes": max_bytes, "allow_local": allow_local})
        raise net_guard.BlockedURLError("host is loopback")

    monkeypatch.setattr(net_guard, "fetch_bytes", fake_fetch_bytes)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True, "show_favicon": True})

    assert "error" not in out
    assert out["items"][0]["thumbnail"] == ""
    assert out["items"][0]["favicon"] == ""
    assert len(seen) == 2
    assert all(call["max_bytes"] == 1 * 1024 * 1024 for call in seen)
    assert all(call["allow_local"] is False for call in seen)
    assert remote_site.requests == []


def test_remote_image_urls_on_a_private_address_are_never_requested(
        host, fake_karakeep, remote_site, net_guard):
    _serve_link(fake_karakeep, remote_site, banner=False)
    remote_site.route("/og/zero-cost.png", raw=_image(), content_type="image/png")
    remote_site.route("/favicon.ico", raw=_image("ICO", (32, 32)), content_type="image/x-icon")
    net_guard.private.add(remote_site.base_url)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True, "show_favicon": True})

    assert "error" not in out
    assert out["items"][0]["thumbnail"] == "" and out["items"][0]["favicon"] == ""
    assert remote_site.requests == []


def test_a_remote_image_redirecting_to_a_private_address_is_not_followed(
        host, fake_karakeep, remote_site, net_guard):
    _serve_link(fake_karakeep, remote_site, banner=False)
    fake_karakeep.api_key = None  # a LAN service that needs no credentials
    fake_karakeep.route("/internal/secret.png", raw=_image(), content_type="image/png")
    remote_site.route("/og/zero-cost.png", status=302, text="",
                      headers={"Location": f"{fake_karakeep.base_url}/internal/secret.png"})
    net_guard.private.add(fake_karakeep.base_url)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})

    assert out["items"][0]["thumbnail"] == ""
    assert _paths(remote_site) == ["/og/zero-cost.png"]
    assert "/internal/secret.png" not in _paths(fake_karakeep)


def test_the_stored_banner_is_still_fetched_from_an_instance_on_a_private_address(
        host, fake_karakeep, remote_site, net_guard):
    _serve_link(fake_karakeep, remote_site)
    fake_karakeep.route(BANNER_PATH, raw=_image("PNG", color=(0, 0, 255)), content_type="image/png")
    net_guard.private.update({fake_karakeep.base_url, remote_site.base_url})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})

    assert out["items"][0]["thumbnail"].startswith("data:image/jpeg;base64,")
    assert remote_site.requests == []


@pytest.mark.parametrize("old_host", ["no app.net_guard", "net_guard without fetch_bytes"])
def test_on_a_host_without_the_guard_remote_images_are_omitted_not_fetched(
        host, fake_karakeep, remote_site, monkeypatch, net_guard, old_host):
    _serve_link(fake_karakeep, remote_site, banner=False)
    remote_site.route("/og/zero-cost.png", raw=_image(), content_type="image/png")
    remote_site.route("/favicon.ico", raw=_image("ICO", (32, 32)), content_type="image/x-icon")
    if old_host == "no app.net_guard":
        monkeypatch.setitem(sys.modules, "app", None)
    else:
        monkeypatch.setattr(net_guard, "fetch_bytes", None)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True, "show_favicon": True, "show_tags": True})

    assert "error" not in out
    (item,) = out["items"]
    assert item["thumbnail"] == "" and item["favicon"] == ""
    assert item["tags"] == ["rust", "programming", "performance"]
    assert remote_site.requests == []


def test_enormous_dimension_png_is_rejected_before_convert(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site, banner=False)
    # 5000x5000 = 25M pixels (> 16M cap), compresses to ~60 KiB as a flat PNG.
    huge_png = _image("PNG", size=(5000, 5000), color=(0, 128, 0))
    assert len(huge_png) < 1 * 1024 * 1024
    remote_site.route("/og/zero-cost.png", raw=huge_png, content_type="image/png")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})

    assert "error" not in out
    assert out["items"][0]["thumbnail"] == ""


def test_large_jpeg_is_prescaled_by_draft_and_inlined(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site, banner=False)
    # 6000x4000 = 24M pixels, but JPEG draft() pre-scales it well below 16M before convert().
    large_jpg = _image("JPEG", size=(6000, 4000), color=(40, 90, 160))
    assert len(large_jpg) < 1 * 1024 * 1024
    remote_site.route("/og/zero-cost.png", raw=large_jpg, content_type="image/jpeg")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})

    assert "error" not in out
    assert out["items"][0]["thumbnail"].startswith("data:image/jpeg;base64,")


def test_eps_postscript_payload_is_rejected_by_format_allowlist(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site, banner=False)
    eps = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 100 100\nshowpage\n"
    remote_site.route("/og/zero-cost.png", raw=eps, content_type="image/png")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})

    assert "error" not in out
    assert out["items"][0]["thumbnail"] == ""


def test_malformed_image_url_does_not_break_the_cell(host, fake_karakeep):
    bm = copy.deepcopy(fixture("GET_bookmarks_page1")["bookmarks"][0])
    bm["content"]["favicon"] = "http://[bad"
    bm["content"]["imageUrl"] = "http://[bad"
    bm["content"].pop("imageAssetId", None)
    fake_karakeep.route("/api/v1/bookmarks", {"bookmarks": [bm], "nextCursor": None})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_favicon": True, "show_thumbnails": True})

    assert "error" not in out
    assert out["items"][0]["favicon"] == ""
    assert out["items"][0]["thumbnail"] == ""


def test_dotdot_asset_id_and_list_id_are_rejected(host, fake_karakeep):
    bm = copy.deepcopy(fixture("GET_bookmarks_page1")["bookmarks"][0])
    bm["content"]["imageAssetId"] = ".."
    bm["content"].pop("imageUrl", None)
    fake_karakeep.route("/api/v1/bookmarks", {"bookmarks": [bm], "nextCursor": None})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True})
    assert "error" not in out
    assert out["items"][0]["thumbnail"] == ""
    assert not any(p.startswith("/api/v1/assets") for p in _paths(fake_karakeep))

    out_list = host.fetch({"source": "list", "list_id": ".."})
    assert out_list["error_code"] == "list_missing"


@pytest.mark.parametrize("size", ["xs", "sm"])
def test_no_thumbnails_at_xs_or_sm_and_none_fetched(host, fake_karakeep, remote_site, size):
    _serve_link(fake_karakeep, remote_site)
    fake_karakeep.route(BANNER_PATH, raw=_image(), content_type="image/png")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_thumbnails": True}, ctx=_size(size))

    assert all("thumbnail" not in i for i in out.get("items", []))  # xs shows Count: no rows at all
    assert _paths(fake_karakeep) == ["/api/v1/bookmarks"]
    assert remote_site.requests == []


def test_thumbnails_are_cached_between_renders(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site)
    fake_karakeep.route(BANNER_PATH, raw=_image(), content_type="image/png")
    host.add_instance("Home", fake_karakeep.base_url)

    first = host.fetch({"show_thumbnails": True})
    second = host.fetch({"show_thumbnails": True})

    assert second["items"][0]["thumbnail"] == first["items"][0]["thumbnail"] != ""
    assert _paths(fake_karakeep).count(BANNER_PATH) == 1


def test_without_pillow_rendering_succeeds_with_no_thumbnails_or_favicons(
        host, fake_karakeep, remote_site, monkeypatch):
    _serve_link(fake_karakeep, remote_site)
    fake_karakeep.route(BANNER_PATH, raw=_image(), content_type="image/png")
    remote_site.route("/favicon.ico", raw=_image("ICO", (32, 32)), content_type="image/x-icon")
    monkeypatch.setitem(sys.modules, "PIL", None)
    monkeypatch.setitem(sys.modules, "PIL.Image", None)

    host.add_instance("Home", fake_karakeep.base_url)
    out = host.fetch({"show_thumbnails": True, "show_favicon": True, "show_tags": True})

    assert "error" not in out
    (item,) = out["items"]
    assert item["thumbnail"] == "" and item["favicon"] == ""
    assert item["tags"] == ["rust", "programming", "performance"]
    assert _paths(fake_karakeep) == ["/api/v1/bookmarks"]  # nothing fetched that can't be used
    assert remote_site.requests == []


def test_a_slow_image_host_costs_at_most_one_request_timeout(host, fake_karakeep, remote_site):
    _serve_link(fake_karakeep, remote_site, banner=False)
    remote_site.route("/og/zero-cost.png", raw=_image(), content_type="image/png", delay=6.0)
    host.add_instance("Home", fake_karakeep.base_url)

    started = time.monotonic()
    out = host.fetch({"show_thumbnails": True})

    assert time.monotonic() - started < 5.0  # <= 4 s per request
    assert "error" not in out
    assert out["items"][0]["thumbnail"] == ""
