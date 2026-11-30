"""Seam 1: karakeep_bookmarks.fetch() for the "All" Source, against the fake Karakeep."""
from __future__ import annotations

import pytest

from conftest import fixture


def test_all_returns_newest_bookmarks_with_title_domain_and_created_at(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"instance": ""})

    assert "error" not in out
    assert out["source"] == "all"
    assert out["instance"] == "Home"
    assert [(i["title"], i["domain"], i["type"], i["created_at"]) for i in out["items"]] == [
        ("Zero-cost abstractions in practice", "blog.example.com", "link", "2026-11-28T09:14:03.000Z"),
        ("Pick up the parcels from the depot", "", "note", "2026-11-27T21:05:00.000Z"),
        ("IMG_2041.jpg", "", "image", "2026-11-26T14:40:12.000Z"),
    ]


def test_all_asks_karakeep_for_newest_first_with_the_instance_api_key(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({})

    (req,) = fake_karakeep.requests
    assert req["path"] == "/api/v1/bookmarks"
    assert req["auth"] == "Bearer good-key"
    assert req["query"]["sortOrder"] == "desc"
    assert req["query"]["includeContent"] == "false"
    assert int(req["query"]["limit"]) <= 100


def test_all_orders_newest_first_even_if_karakeep_does_not(host, fake_karakeep):
    page = fixture("GET_bookmarks_page1")
    page["bookmarks"].reverse()
    fake_karakeep.route("/api/v1/bookmarks", page)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({})

    dates = [i["created_at"] for i in out["items"]]
    assert dates == sorted(dates, reverse=True)


def test_untitled_link_falls_back_to_its_url_and_pdf_to_its_title(host, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks", fixture("GET_bookmarks_page2"))
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"include_archived": True})  # the untitled link is archived

    assert [(i["title"], i["domain"], i["type"]) for i in out["items"]] == [
        ("Attention Is All You Need", "", "pdf"),
        ("http://192.168.1.20:8080/status/", "192.168.1.20:8080", "link"),
    ]


def test_uses_the_first_instance_when_the_cell_has_none_selected(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)
    host.add_instance("Work", "http://127.0.0.1:9", api_key="other")

    out = host.fetch({"instance": ""})

    assert out["instance"] == "Home"
    assert fake_karakeep.requests[-1]["auth"] == "Bearer good-key"


def test_uses_the_selected_instance(host, fake_karakeep):
    host.add_instance("Home", "http://127.0.0.1:9", api_key="other")
    work = host.add_instance("Work", fake_karakeep.base_url)

    out = host.fetch({"instance": work})

    assert out["instance"] == "Work"
    assert len(out["items"]) == 3


def test_the_payload_never_carries_the_api_key(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)
    import json
    assert "good-key" not in json.dumps(host.fetch({}))


@pytest.mark.parametrize("kind,route", [
    ("unauthorized", {"status": 401, "text": "Unauthorized"}),
    ("other", {"status": 500, "text": "Internal server error"}),
])
def test_karakeep_errors_become_error_payloads_not_exceptions(host, fake_karakeep, kind, route):
    fake_karakeep.route("/api/v1/bookmarks", **route)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({})

    assert out["error_code"] == kind
    assert isinstance(out["error"], str) and out["error"]
