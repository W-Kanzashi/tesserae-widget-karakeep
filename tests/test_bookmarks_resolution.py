"""Seam 1: how fetch() resolves the cell's Instance before talking to Karakeep."""
from __future__ import annotations


def test_unknown_instance_is_an_explicit_error_never_a_fallback(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"instance": "deleted-id"})

    assert out["error_code"] == "instance_missing"
    assert fake_karakeep.requests == []


def test_no_instances_yet_shows_demo_bookmarks_of_every_type_without_network(host, fake_karakeep):
    out = host.fetch({})

    assert "error" not in out
    assert out["demo"] is True
    assert out["source"] == "all"
    types = {i["type"] for i in out["items"]}
    assert {"link", "note", "image", "pdf"} <= types
    for item in out["items"]:
        assert item["id"] and item["title"] and item["created_at"]
        assert bool(item["domain"]) == (item["type"] == "link")
    assert fake_karakeep.requests == []


def test_core_disabled_or_missing(host):
    host.registry.plugins.pop("karakeep_core")
    assert host.fetch({})["error_code"] == "core_missing"
