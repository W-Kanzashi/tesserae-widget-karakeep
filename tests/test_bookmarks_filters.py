"""Seam 1: Filters (Types, Since, Include archived, Max items) and Bookmark Type rows.

Filters compose with every Source. ``GET /bookmarks`` takes ``archived=false``; List and
Tag endpoints ignore it, so the widget always filters locally too. Search-based Sources
(Feed, Search Query) get the filters pushed into the query, qualifiers first and a
user-typed query in parentheses, and are re-filtered locally anyway.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import pytest

from conftest import fixture

READING = "l1a2b3c4d5e6f7g8h9i0j1kl"
RUST_TAG = "t1h4n8c2v6x0m3k7q9w5b1ea"
HN_FEED = "r1s2t3u4v5w6x7y8z9a0b1cd"
_KINDS = {"link": "bookmark_link", "note": "bookmark_text", "image": "bookmark_image", "pdf": "bookmark_pdf"}


def _iso(hours_ago: float) -> str:
    when = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    return when.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def bm(bid: str, kind: str = "link", *, hours_ago: float = 1.0, archived: bool = False) -> dict:
    """A realistic Bookmark of the given Bookmark Type (from the fixtures), re-identified and re-dated."""
    b = copy.deepcopy(fixture(_KINDS[kind]))
    b.update(id=bid, createdAt=_iso(hours_ago), archived=archived)
    return b


def page(*bookmarks: dict, cursor: str | None = None) -> dict:
    return {"bookmarks": list(bookmarks), "nextCursor": cursor}


def ids(out: dict) -> list[str]:
    assert "error" not in out, out
    return [i["id"] for i in out["items"]]


def _serve_list(fake_karakeep, body: dict) -> None:
    fake_karakeep.route(f"/api/v1/lists/{READING}", fixture("GET_lists")["lists"][0])
    fake_karakeep.route(f"/api/v1/lists/{READING}/bookmarks", body)


def _serve_tag(fake_karakeep, body: dict) -> None:
    fake_karakeep.route(f"/api/v1/tags/{RUST_TAG}", fixture("GET_tags")["tags"][0])
    fake_karakeep.route(f"/api/v1/tags/{RUST_TAG}/bookmarks", body)


def _serve_search(fake_karakeep, body: dict) -> None:
    fake_karakeep.route("/api/v1/feeds", fixture_name="GET_feeds")
    fake_karakeep.route("/api/v1/bookmarks/search", body)


# Every Source, with a way to serve one page of Bookmarks to it.
SOURCES = {
    "all": ({"source": "all"}, lambda fk, body: fk.route("/api/v1/bookmarks", body)),
    "favourites": ({"source": "favourites"}, lambda fk, body: fk.route("/api/v1/bookmarks", body)),
    "list": ({"source": "list", "list_id": READING}, _serve_list),
    "tag": ({"source": "tag", "tag_id": RUST_TAG}, _serve_tag),
    "feed": ({"source": "feed", "feed_id": HN_FEED}, _serve_search),
    "all_feeds": ({"source": "feed", "feed_id": "__all__"}, _serve_search),
    "search": ({"source": "search", "query": "#rust"}, _serve_search),
}

MIXED = page(
    bm("link-new", "link", hours_ago=2),
    bm("note-old", "note", hours_ago=3 * 24),
    bm("img-archived", "image", hours_ago=4 * 24, archived=True),
    bm("pdf-older", "pdf", hours_ago=10 * 24),
    bm("link-ancient", "link", hours_ago=60 * 24),
)


def _bookmark_requests(fake_karakeep) -> list[dict]:
    return [r for r in fake_karakeep.requests if r["path"].endswith(("/bookmarks", "/bookmarks/search"))]


# --------------------------------------------------------------------------- each filter × every Source

@pytest.mark.parametrize("source", SOURCES)
def test_archived_bookmarks_are_hidden_by_default_for_every_source(host, fake_karakeep, source):
    options, serve = SOURCES[source]
    serve(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch(dict(options))

    assert ids(out) == ["link-new", "note-old", "pdf-older", "link-ancient"]


@pytest.mark.parametrize("source", SOURCES)
def test_include_archived_shows_them_for_every_source(host, fake_karakeep, source):
    options, serve = SOURCES[source]
    serve(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({**options, "include_archived": True})

    assert ids(out) == ["link-new", "note-old", "img-archived", "pdf-older", "link-ancient"]


@pytest.mark.parametrize("source", SOURCES)
def test_types_show_only_the_picked_bookmark_types_for_every_source(host, fake_karakeep, source):
    options, serve = SOURCES[source]
    serve(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({**options, "types": ["note", "pdf"]})

    assert ids(out) == ["note-old", "pdf-older"]


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("since,expected", [
    ("24h", ["link-new"]),
    ("7d", ["link-new", "note-old"]),
    ("30d", ["link-new", "note-old", "pdf-older"]),
    ("any", ["link-new", "note-old", "pdf-older", "link-ancient"]),
])
def test_since_drops_older_bookmarks_for_every_source(host, fake_karakeep, source, since, expected):
    options, serve = SOURCES[source]
    serve(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({**options, "since": since})

    assert ids(out) == expected


@pytest.mark.parametrize("source", SOURCES)
def test_max_items_caps_the_rows_for_every_source(host, fake_karakeep, source):
    options, serve = SOURCES[source]
    serve(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({**options, "max_items": 2})

    assert ids(out) == ["link-new", "note-old"]


@pytest.mark.parametrize("source", SOURCES)
def test_filters_combine_for_every_source(host, fake_karakeep, source):
    options, serve = SOURCES[source]
    serve(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({**options, "types": ["image", "link"], "since": "30d", "include_archived": True})

    assert ids(out) == ["link-new", "img-archived"]


# --------------------------------------------------------------------------- option values

def test_no_types_picked_means_every_type(host, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks", MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    assert ids(host.fetch({"types": []})) == ids(host.fetch({})) == [
        "link-new", "note-old", "pdf-older", "link-ancient"]


def test_types_accept_a_comma_separated_string_from_hand_written_cells(host, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks", MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    assert ids(host.fetch({"types": "pdf, note"})) == ["note-old", "pdf-older"]


@pytest.mark.parametrize("junk", [5, 3.5, True, None, {"pdf": 1}])
def test_junk_types_in_a_hand_written_cell_never_break_the_render(host, fake_karakeep, junk):
    fake_karakeep.route("/api/v1/bookmarks", MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"types": junk})

    assert "error" not in out, out
    assert "items" in out


def test_max_items_defaults_to_20(host, fake_karakeep):
    many = page(*(bm(f"b{n:02}", hours_ago=n + 1) for n in range(30)))
    fake_karakeep.route("/api/v1/bookmarks", many)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({})

    assert ids(out) == [f"b{n:02}" for n in range(20)]


@pytest.mark.parametrize("value,count", [(0, 1), (-5, 1), ("junk", 20), (None, 20), ("3", 3), (500, 30)])
def test_max_items_is_clamped_to_a_sane_range(host, fake_karakeep, value, count):
    many = page(*(bm(f"b{n:02}", hours_ago=n + 1) for n in range(30)))
    fake_karakeep.route("/api/v1/bookmarks", many)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"max_items": value})

    assert len(ids(out)) == count
    assert int(fake_karakeep.requests[-1]["query"]["limit"]) <= 100


# --------------------------------------------------------------------------- what Karakeep is asked

def test_all_and_favourites_ask_karakeep_to_leave_out_archived(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({"source": "all"})
    host.fetch({"source": "favourites"})
    host.fetch({"source": "all", "include_archived": True})

    hidden_all, hidden_fav, included = fake_karakeep.requests
    assert hidden_all["query"]["archived"] == "false"
    assert hidden_fav["query"]["archived"] == "false" and hidden_fav["query"]["favourited"] == "true"
    assert "archived" not in included["query"]


def test_list_and_tag_requests_carry_no_archived_parameter(host, fake_karakeep):
    # Karakeep ignores it there; filtering happens on the Tesserae side.
    _serve_list(fake_karakeep, MIXED)
    _serve_tag(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({"source": "list", "list_id": READING})
    host.fetch({"source": "tag", "tag_id": RUST_TAG})

    for req in _bookmark_requests(fake_karakeep):
        assert "archived" not in req["query"]


def test_search_query_gets_the_filters_first_and_the_users_query_in_parentheses(host, fake_karakeep):
    _serve_search(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({"source": "search", "query": " android or #rust ", "types": ["link", "note"], "since": "7d"})

    (req,) = fake_karakeep.requests
    assert req["query"]["q"] == "-is:archived age:<7d (is:link or is:text) (android or #rust)"
    assert req["query"]["sortOrder"] == "desc"


@pytest.mark.parametrize("since,qualifier", [("24h", "age:<1d"), ("7d", "age:<7d"), ("30d", "age:<30d")])
def test_since_is_pushed_into_search_as_an_age_qualifier(host, fake_karakeep, since, qualifier):
    _serve_search(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({"source": "feed", "feed_id": "__all__", "since": since, "include_archived": True})

    (req,) = fake_karakeep.requests
    assert req["query"]["q"] == f"{qualifier} source:rss"


def test_feed_search_gets_the_archived_qualifier_before_the_feed(host, fake_karakeep):
    _serve_search(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({"source": "feed", "feed_id": HN_FEED})

    (req,) = _bookmark_requests(fake_karakeep)
    assert req["query"]["q"] == '-is:archived feed:"Hacker News"'


@pytest.mark.parametrize("types,qualifier", [
    (["image"], "is:media"),
    (["pdf"], "is:media"),
    (["image", "pdf"], "is:media"),
    (["link"], "is:link"),
    (["note", "image"], "(is:text or is:media)"),
])
def test_types_are_pushed_into_search_with_karakeeps_coarse_types(host, fake_karakeep, types, qualifier):
    _serve_search(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({"source": "search", "query": "#rust", "types": types, "include_archived": True})

    (req,) = fake_karakeep.requests
    assert req["query"]["q"] == f"{qualifier} (#rust)"


def test_all_four_types_push_nothing(host, fake_karakeep):
    _serve_search(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "search", "query": "#rust", "include_archived": True,
                      "types": ["link", "note", "image", "pdf"]})

    assert len(ids(out)) == 5
    (req,) = fake_karakeep.requests
    assert req["query"]["q"] == "#rust"


def test_a_query_with_unbalanced_parentheses_is_sent_verbatim_and_filtered_locally(host, fake_karakeep):
    _serve_search(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)
    query = "(#rust or #go"

    out = host.fetch({"source": "search", "query": query, "types": ["note"]})

    assert ids(out) == ["note-old"]
    (req,) = fake_karakeep.requests
    assert req["query"]["q"] == query


@pytest.mark.parametrize("opts", [{"since": "30d"}, {"types": ["link"]}, {}],
                         ids=["since", "types", "archived-hidden"])
def test_a_query_with_unbalanced_parentheses_over_fetches_full_pages(host, fake_karakeep, opts):
    # Nothing can be pushed into such a query, so every filter (hiding archived
    # included) drops rows locally: ask for Karakeep's largest page, not Max items.
    _serve_search(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({"source": "search", "query": "(#rust or #go", "max_items": 7, **opts})

    assert fake_karakeep.requests[0]["query"]["limit"] == "100"


def test_search_results_are_re_filtered_locally(host, fake_karakeep):
    # v0.32–0.34 mis-lex words starting with and/or, so Karakeep may ignore pushed qualifiers.
    _serve_search(fake_karakeep, MIXED)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "search", "query": "order", "types": ["image"], "since": "7d",
                      "include_archived": True})

    assert ids(out) == ["img-archived"]


# --------------------------------------------------------------------------- over-fetching

def test_image_only_over_fetches_pages_until_max_items_is_filled(host, fake_karakeep):
    first = page(*(bm(f"l{n}", "link", hours_ago=n + 1) for n in range(3)), bm("i1", "image", hours_ago=4),
                 cursor="c1")
    second = page(bm("p1", "pdf", hours_ago=5), bm("i2", "image", hours_ago=6), bm("l9", "link", hours_ago=7),
                  cursor="c2")
    third = page(bm("i3", "image", hours_ago=8), bm("i4", "image", hours_ago=9), cursor="c3")
    fake_karakeep.route("/api/v1/bookmarks", first)
    fake_karakeep.route("/api/v1/bookmarks", second, query={"cursor": "c1"})
    fake_karakeep.route("/api/v1/bookmarks", third, query={"cursor": "c2"})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"types": ["image"], "max_items": 3})

    assert ids(out) == ["i1", "i2", "i3"]
    assert [r["query"].get("cursor") for r in fake_karakeep.requests] == [None, "c1", "c2"]
    assert all(r["query"]["limit"] == "100" for r in fake_karakeep.requests)


def test_pdf_only_on_search_pushes_media_and_splits_image_from_pdf_locally(host, fake_karakeep):
    first = page(bm("i1", "image", hours_ago=1), bm("i2", "image", hours_ago=2), cursor="2")
    second = page(bm("p1", "pdf", hours_ago=3), bm("i3", "image", hours_ago=4), cursor="4")
    third = page(bm("p2", "pdf", hours_ago=5))
    _serve_search(fake_karakeep, first)
    fake_karakeep.route("/api/v1/bookmarks/search", second, query={"cursor": "2"})
    fake_karakeep.route("/api/v1/bookmarks/search", third, query={"cursor": "4"})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "search", "query": "#papers", "types": ["pdf"]})

    assert ids(out) == ["p1", "p2"]
    assert [i["type"] for i in out["items"]] == ["pdf", "pdf"]
    assert {r["query"]["q"] for r in fake_karakeep.requests} == {"-is:archived is:media (#papers)"}


def test_over_fetching_stops_once_max_items_is_filled(host, fake_karakeep):
    first = page(bm("i1", "image", hours_ago=1), bm("i2", "image", hours_ago=2), cursor="c1")
    fake_karakeep.route("/api/v1/bookmarks", first)
    fake_karakeep.route("/api/v1/bookmarks", page(bm("i3", "image", hours_ago=3)), query={"cursor": "c1"})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"types": ["image"], "max_items": 2})

    assert ids(out) == ["i1", "i2"]
    assert len(fake_karakeep.requests) == 1


def test_over_fetching_stops_at_a_page_cap_and_shows_what_it_found(host, fake_karakeep):
    # A huge Source with no matches: never scan it all (12 s hydration budget).
    fake_karakeep.route("/api/v1/bookmarks", page(bm("i0", "image"), bm("l0", "link"), cursor="c1"))
    for n in range(1, 50):
        fake_karakeep.route("/api/v1/bookmarks", page(bm(f"l{n}", "link", hours_ago=n + 1), cursor=f"c{n + 1}"),
                            query={"cursor": f"c{n}"})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"types": ["image"]})

    assert ids(out) == ["i0"]
    assert 1 < len(fake_karakeep.requests) <= 5


def test_without_local_filtering_one_page_of_max_items_is_enough(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({"max_items": 7})

    (req,) = fake_karakeep.requests
    assert req["query"]["limit"] == "7"


# --------------------------------------------------------------------------- Bookmark Type rows

def test_rows_for_each_bookmark_type(host, fake_karakeep):
    untitled_pdf = bm("pdf-untitled", "pdf", hours_ago=4)
    untitled_pdf["title"] = None
    fake_karakeep.route("/api/v1/bookmarks", page(
        bm("link", "link", hours_ago=1), bm("note", "note", hours_ago=2), bm("image", "image", hours_ago=3),
        untitled_pdf, bm("pdf", "pdf", hours_ago=5)))
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({})

    link = fixture("bookmark_link")
    assert [(i["id"], i["type"], i["title"], i["domain"]) for i in out["items"]] == [
        ("link", "link", link["title"] or link["content"]["title"], "blog.example.com"),
        ("note", "note", "Pick up the parcels from the depot", ""),   # first line; client shows "note"
        ("image", "image", "IMG_2041.jpg", ""),                       # file name; client shows "image"
        ("pdf-untitled", "pdf", "attention-is-all-you-need.pdf", ""),  # file name; client shows "PDF"
        ("pdf", "pdf", "Attention Is All You Need", ""),              # title wins over the file name
    ]
    assert all(i["created_at"].endswith("Z") for i in out["items"])
