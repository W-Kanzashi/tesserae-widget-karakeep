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
