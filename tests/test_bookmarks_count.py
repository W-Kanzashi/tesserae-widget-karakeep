"""Seam 1: the Count display.

Count shows how many Bookmarks the List would show (same Source and filters). Karakeep
has no per-Source totals, so the widget pages through the Source (100 per page) and stops
at 500 ("500+"), or earlier when the fetch budget runs out (a partial count, also "+").
Extra-small cells always use Count.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from test_bookmarks_filters import MIXED, SOURCES, bm, ids, page

XS = {"cell_w": 180, "cell_h": 180}


def _serve_many(fake_karakeep, total: int, *, kind: str = "link", path: str = "/api/v1/bookmarks") -> None:
    """``total`` Bookmarks in pages of 100 behind opaque cursors (the last page has none)."""
    pages = [list(range(start, min(start + 100, total))) for start in range(0, max(total, 1), 100)]
    for n, numbers in enumerate(pages):
        cursor = f"c{n + 1}" if n + 1 < len(pages) else None
        body = page(*(bm(f"b{i}", kind, hours_ago=i / 100 + 1) for i in numbers), cursor=cursor)
        fake_karakeep.route(path, body, query={"cursor": f"c{n}"} if n else None)


def _bookmark_requests(fake_karakeep) -> list[dict]:
    return [r for r in fake_karakeep.requests if r["path"].endswith(("/bookmarks", "/bookmarks/search"))]


def test_count_shows_how_many_bookmarks_the_source_holds(host, fake_karakeep):
    _serve_many(fake_karakeep, 237)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"display": "count"})

    assert "error" not in out, out
    assert out["display"] == "count"
    assert out["count"] == 237
    assert out["capped"] is False
    assert out["instance"] == "Home"
    assert out["source"] == "all"
    reqs = _bookmark_requests(fake_karakeep)
    assert [r["query"].get("cursor") for r in reqs] == [None, "c1", "c2"]
    assert all(r["query"]["limit"] == "100" for r in reqs)


def test_count_carries_the_source_name_for_the_caption(host, fake_karakeep):
    options, serve = SOURCES["list"]
    serve(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({**options, "display": "count", "title": " My reading "})

    assert out["source"] == "list"
    assert out["source_name"] == "Reading"
    assert out["title"] == "My reading"


@pytest.mark.parametrize("source", list(SOURCES))
@pytest.mark.parametrize("filters", [
    {},
    {"include_archived": True},
    {"types": ["link", "pdf"]},
    {"since": "7d"},
    {"types": ["note", "image"], "since": "30d", "include_archived": True},
])
def test_count_counts_exactly_what_the_list_shows_for_every_source_and_filter(host, fake_karakeep, source, filters):
    options, serve = SOURCES[source]
    serve(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    listed = ids(host.fetch({**options, **filters}))
    counted = host.fetch({**options, **filters, "display": "count"})

    assert counted["count"] == len(listed)
    assert counted["capped"] is False


def test_count_ignores_max_items(host, fake_karakeep):
    _serve_many(fake_karakeep, 150)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"display": "count", "max_items": 3})

    assert out["count"] == 150


def test_count_stops_at_500_and_says_so(host, fake_karakeep):
    _serve_many(fake_karakeep, 1234)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"display": "count"})

    assert out["count"] == 500
    assert out["capped"] is True
    assert len(_bookmark_requests(fake_karakeep)) == 5


def test_exactly_500_bookmarks_is_an_exact_count(host, fake_karakeep):
    _serve_many(fake_karakeep, 500)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"display": "count"})

    assert out["count"] == 500
    assert out["capped"] is False


def test_a_filtered_count_scans_at_most_500_bookmarks_and_shows_a_lower_bound(host, fake_karakeep):
    # 1000 Bookmarks, every other one archived: only 500 of them can be scanned.
    pages = [[bm(f"b{i}", hours_ago=i / 100 + 1, archived=bool(i % 2)) for i in range(s, s + 100)]
             for s in range(0, 1000, 100)]
    options, serve = SOURCES["list"]
    serve(fake_karakeep, page(*pages[0], cursor="c1"))
    for n in range(1, 10):
        fake_karakeep.route("/api/v1/lists/l1a2b3c4d5e6f7g8h9i0j1kl/bookmarks",
                            page(*pages[n], cursor=f"c{n + 1}" if n < 9 else None), query={"cursor": f"c{n}"})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({**options, "display": "count"})

    assert out["count"] == 250
    assert out["capped"] is True
    assert len(_bookmark_requests(fake_karakeep)) == 5


def test_a_search_count_stops_at_500(host, fake_karakeep):
    options, serve = SOURCES["search"]
    serve(fake_karakeep, {"bookmarks": [], "nextCursor": None})
    _serve_many(fake_karakeep, 900, path="/api/v1/bookmarks/search")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({**options, "display": "count"})

    assert (out["count"], out["capped"]) == (500, True)
    assert len(_bookmark_requests(fake_karakeep)) == 5


def test_when_the_budget_runs_out_count_shows_what_it_counted_so_far(host, fake_karakeep):
    # Each page takes 2.1 s: a third request would no longer fit the ≈8 s budget.
    for n in range(5):
        body = page(*(bm(f"b{n}-{i}", hours_ago=n + i / 1000 + 1) for i in range(100)), cursor=f"c{n + 1}")
        fake_karakeep.route("/api/v1/bookmarks", body, delay=2.1, query={"cursor": f"c{n}"} if n else None)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"display": "count"})

    assert out["count"] == 200
    assert out["capped"] is True
    assert len(_bookmark_requests(fake_karakeep)) == 2


# --------------------------------------------------------------------------- xs

def test_xs_cells_always_count(host, fake_karakeep):
    _serve_many(fake_karakeep, 42)
    host.add_instance("Home", fake_karakeep.base_url)

    for options in ({}, {"display": "list"}, {"display": "count"}):
        out = host.fetch(options, ctx=XS)
        assert out["display"] == "count"
        assert out["count"] == 42
        assert "items" not in out


@pytest.mark.parametrize("size", [(380, 240), (640, 400), (1200, 800)])
def test_larger_cells_list_by_default(host, fake_karakeep, size):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({}, ctx={"cell_w": size[0], "cell_h": size[1]})

    assert out["display"] == "list"
    assert ids(out)


def test_demo_payload_counts_too(host):
    out = host.fetch({}, ctx=XS)

    assert out["demo"] is True
    assert out["display"] == "count"
    assert out["count"] > 0


# --------------------------------------------------------------------------- cache / errors

def test_a_failed_count_serves_the_last_good_count_marked_stale(host, fake_karakeep):
    _serve_many(fake_karakeep, 42)
    host.add_instance("Home", fake_karakeep.base_url)
    first = host.fetch({"display": "count"})

    fake_karakeep.api_key = "rotated"
    out = host.fetch({"display": "count"})

    assert out["count"] == first["count"] == 42
    assert out["stale"]["error_code"] == "unauthorized"


def test_list_and_count_cells_keep_their_own_last_good_payload(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)
    host.fetch({"display": "count", "refresh": "60"})

    out = host.fetch({"display": "list", "refresh": "60"})

    assert out["display"] == "list"


def test_count_errors_are_error_cards(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"display": "count", "source": "list"})

    assert out["error_code"] == "list_unset"


# --------------------------------------------------------------------------- manifest

def test_display_is_an_always_visible_option_defaulting_to_list():
    manifest = json.loads((Path(__file__).parents[1] / "karakeep_bookmarks" / "plugin.json").read_text())
    (opt,) = [o for o in manifest["cell_options"] if o["name"] == "display"]
    assert opt["type"] == "select"
    assert opt["default"] == "list"
    assert [c["value"] for c in opt["choices"]] == ["list", "count"]
    assert not opt.get("advanced")
