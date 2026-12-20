"""Opt-in Seam 1 integration tests against a real Karakeep Instance.

Run with ``KARAKEEP_URL`` and ``KARAKEEP_API_KEY`` set (``pytest -m integration``);
skipped otherwise, so CI stays offline. Real data is unknown, so these assert the
payload contract (shape, ordering, error codes), not fixture values. Read-only:
they never write to the Instance.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

BOOKMARK_TYPES = {"link", "note", "image", "pdf", "unknown"}
ITEM_KEYS = {"id", "title", "domain", "type", "created_at"}


def test_all_source_returns_newest_bookmarks_from_the_real_instance(host, real_karakeep):
    host.add_instance("Real", real_karakeep.base_url, api_key=real_karakeep.api_key)

    out = host.fetch({})

    assert "error" not in out, out
    assert out["source"] == "all"
    assert out["instance"] == "Real"
    items = out["items"]
    assert isinstance(items, list) and len(items) <= 100
    for item in items:
        assert ITEM_KEYS <= set(item), item
        assert item["type"] in BOOKMARK_TYPES, item
        assert isinstance(item["title"], str) and item["title"].strip(), item
        assert isinstance(item["domain"], str)
    dates = [i["created_at"] for i in items]
    assert dates == sorted(dates, reverse=True)


@pytest.mark.parametrize("size,w,h", [("xs", 180, 180), ("sm", 380, 240),
                                      ("md", 640, 400), ("lg", 1200, 800)])
def test_every_size_renders_without_error(host, real_karakeep, size, w, h):
    host.add_instance("Real", real_karakeep.base_url, api_key=real_karakeep.api_key)

    out = host.fetch({}, ctx={"cell_w": w, "cell_h": h})

    assert "error" not in out, out


def test_a_rejected_api_key_is_reported_as_unauthorized(host, real_karakeep):
    host.add_instance("Real", real_karakeep.base_url, api_key="not-a-real-karakeep-key")

    out = host.fetch({})

    assert out["error_code"] == "unauthorized", out


def test_the_instance_dropdown_lists_the_real_instance(host, real_karakeep):
    host.add_instance("Real", real_karakeep.base_url, api_key=real_karakeep.api_key)

    with host.app.app_context():
        rows = host.registry.get("karakeep_bookmarks").server_module.choices("instances", {})

    assert [r["label"] for r in rows] == ["Real"]


def test_favourites_source_returns_only_valid_rows(host, real_karakeep):
    host.add_instance("Real", real_karakeep.base_url, api_key=real_karakeep.api_key)

    out = host.fetch({"source": "favourites"})

    assert "error" not in out, out
    assert out["source"] == "favourites"
    for item in out["items"]:
        assert ITEM_KEYS <= set(item), item
        assert item["type"] in BOOKMARK_TYPES, item


def test_show_content_returns_the_first_lines_of_each_bookmark(host, real_karakeep):
    host.add_instance("Real", real_karakeep.base_url, api_key=real_karakeep.api_key)

    out = host.fetch({"show_content": "2"})

    assert "error" not in out, out
    assert out["excerpt_lines"] == 2
    for item in out["items"]:
        assert isinstance(item["excerpt"], str), item
        assert len(item["excerpt"].splitlines()) <= 2, item


def test_count_display_returns_a_count(host, real_karakeep):
    host.add_instance("Real", real_karakeep.base_url, api_key=real_karakeep.api_key)

    out = host.fetch({"display": "count"})

    assert "error" not in out, out
    assert out["display"] == "count"
    assert isinstance(out["count"], int) and 0 <= out["count"] <= 500
    assert isinstance(out["capped"], bool)
    assert "items" not in out


def test_filters_keep_only_recent_links(host, real_karakeep):
    from datetime import datetime, timedelta, timezone

    host.add_instance("Real", real_karakeep.base_url, api_key=real_karakeep.api_key)

    out = host.fetch({"since": "30d", "types": ["link"]})

    assert "error" not in out, out
    cutoff = datetime.now(timezone.utc) - timedelta(days=30, minutes=5)
    for item in out["items"]:
        assert item["type"] == "link", item
        created = datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
        assert created >= cutoff, item


@pytest.mark.parametrize("name", ["lists", "tags", "feeds"])
def test_lists_tags_and_feeds_dropdowns_load_from_the_real_instance(host, real_karakeep, name):
    iid = host.add_instance("Real", real_karakeep.base_url, api_key=real_karakeep.api_key)

    with host.app.app_context():
        rows = host.registry.get("karakeep_bookmarks").server_module.choices(name, {"instance": iid})

    assert rows, rows
    for row in rows:
        assert set(row) <= {"value", "label", "note"}, row
        assert isinstance(row["label"], str) and row["label"], row
    if any(r.get("note") for r in rows):  # an empty account or missing scope: one hint row
        assert len(rows) == 1 and not rows[0]["label"].startswith("Couldn't load"), rows
    else:
        assert all(r["value"] for r in rows), rows
    if name == "feeds":
        assert rows[0]["label"] == "All feeds" or rows[0].get("note"), rows
