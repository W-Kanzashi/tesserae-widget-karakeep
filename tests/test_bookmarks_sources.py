"""Seam 1: karakeep_bookmarks.fetch() Source mapping (Favourites, List, Tag) and header."""
from __future__ import annotations

from conftest import fixture

READING = "l1a2b3c4d5e6f7g8h9i0j1kl"
RUST_TAG = "t1h4n8c2v6x0m3k7q9w5b1ea"


def test_favourites_asks_karakeep_for_favourited_bookmarks(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "favourites"})

    assert out["source"] == "favourites"
    assert len(out["items"]) == 3
    (req,) = fake_karakeep.requests
    assert req["path"] == "/api/v1/bookmarks"
    assert req["query"]["favourited"] == "true"
    assert req["query"]["sortOrder"] == "desc"


def _serve_reading_list(fake_karakeep):
    fake_karakeep.route(f"/api/v1/lists/{READING}", fixture("GET_lists")["lists"][0])
    fake_karakeep.route(f"/api/v1/lists/{READING}/bookmarks", fixture_name="GET_bookmarks_page1")


def test_list_shows_the_list_bookmarks_under_the_list_name(host, fake_karakeep):
    _serve_reading_list(fake_karakeep)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "list", "list_id": READING})

    assert "error" not in out
    assert out["source"] == "list"
    assert out["source_name"] == "Reading"
    assert [i["title"] for i in out["items"]][0] == "Zero-cost abstractions in practice"
    reqs = {r["path"]: r["query"] for r in fake_karakeep.requests}
    assert set(reqs) == {f"/api/v1/lists/{READING}", f"/api/v1/lists/{READING}/bookmarks"}
    assert reqs[f"/api/v1/lists/{READING}/bookmarks"]["sortOrder"] == "desc"
    assert "favourited" not in reqs[f"/api/v1/lists/{READING}/bookmarks"]


def _serve_rust_tag(fake_karakeep, bookmarks="GET_bookmarks_page1"):
    fake_karakeep.route(f"/api/v1/tags/{RUST_TAG}", fixture("GET_tags")["tags"][0])
    fake_karakeep.route(f"/api/v1/tags/{RUST_TAG}/bookmarks", fixture_name=bookmarks)


def test_tag_shows_the_tag_bookmarks_under_the_tag_name(host, fake_karakeep):
    _serve_rust_tag(fake_karakeep)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "tag", "tag_id": RUST_TAG, "list_id": READING})

    assert "error" not in out
    assert out["source"] == "tag"
    assert out["source_name"] == "rust"
    assert len(out["items"]) == 3
    paths = {r["path"] for r in fake_karakeep.requests}
    assert paths == {f"/api/v1/tags/{RUST_TAG}", f"/api/v1/tags/{RUST_TAG}/bookmarks"}


def test_a_list_that_no_longer_exists_asks_to_re_pick_it(host, fake_karakeep):
    fake_karakeep.route(f"/api/v1/lists/{READING}", status=404, text="List not found")
    fake_karakeep.route(f"/api/v1/lists/{READING}/bookmarks", status=404, text="List not found")
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "list", "list_id": READING})

    assert out["error_code"] == "list_missing"
    assert "List" in out["error"]


def test_a_tag_that_no_longer_exists_asks_to_re_pick_it(host, fake_karakeep):
    # Karakeep answers an unknown tag's bookmarks with 200 + empty; only /tags/{id} says 404.
    fake_karakeep.route(f"/api/v1/tags/{RUST_TAG}", status=404, text="Tag not found")
    fake_karakeep.route(f"/api/v1/tags/{RUST_TAG}/bookmarks", {"bookmarks": [], "nextCursor": None})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "tag", "tag_id": RUST_TAG})

    assert out["error_code"] == "tag_missing"
    assert "Tag" in out["error"]


def test_list_source_without_a_chosen_list_asks_to_pick_one(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "list", "list_id": ""})

    assert out["error_code"] == "list_unset"
    assert fake_karakeep.requests == []


def test_header_defaults_to_the_source_and_title_overrides_it(host, fake_karakeep):
    _serve_reading_list(fake_karakeep)
    host.add_instance("Home", fake_karakeep.base_url)

    default = host.fetch({"source": "list", "list_id": READING, "title": "  "})
    custom = host.fetch({"source": "list", "list_id": READING, "title": " To read "})
    favourites = host.fetch({"source": "favourites", "list_id": READING})

    assert (default["source"], default["source_name"], default["title"]) == ("list", "Reading", "")
    assert custom["title"] == "To read"
    assert (favourites["source"], favourites["source_name"], favourites["title"]) == ("favourites", "", "")


HN_FEED = "r1s2t3u4v5w6x7y8z9a0b1cd"


def _serve_feeds_and_search(fake_karakeep, search="GET_bookmarks_search_last"):
    fake_karakeep.route("/api/v1/feeds", fixture_name="GET_feeds")
    fake_karakeep.route("/api/v1/bookmarks/search", fixture_name=search)


def test_feed_shows_that_feed_bookmarks_under_feed_name(host, fake_karakeep):
    _serve_feeds_and_search(fake_karakeep)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "feed", "feed_id": HN_FEED})

    assert "error" not in out
    assert (out["source"], out["source_name"]) == ("feed", "Hacker News")
    assert len(out["items"]) == len(fixture("GET_bookmarks_search_last")["bookmarks"])
    searches = [r for r in fake_karakeep.requests if r["path"] == "/api/v1/bookmarks/search"]
    (req,) = searches
    assert req["query"]["q"] == '-is:archived feed:"Hacker News"'
    assert req["query"]["sortOrder"] == "desc"


def test_all_feeds_shows_every_feed_bookmark(host, fake_karakeep):
    _serve_feeds_and_search(fake_karakeep)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "feed", "feed_id": "__all__"})

    assert "error" not in out
    assert (out["source"], out["source_name"]) == ("feed", "")
    (req,) = fake_karakeep.requests
    assert req["path"] == "/api/v1/bookmarks/search"
    assert req["query"]["q"] == "-is:archived source:rss"
    assert req["query"]["sortOrder"] == "desc"


def test_a_feed_that_no_longer_exists_asks_to_re_pick_it(host, fake_karakeep):
    _serve_feeds_and_search(fake_karakeep)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "feed", "feed_id": "r9deleteddeleteddeleted0"})

    assert out["error_code"] == "feed_missing"
    assert "Feed no longer exists" in out["error"]
    assert [r["path"] for r in fake_karakeep.requests] == ["/api/v1/feeds"]


def test_feed_source_without_a_chosen_feed_asks_to_pick_one(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "feed"})

    assert out["error_code"] == "feed_unset"
    assert fake_karakeep.requests == []


def test_a_feed_whose_name_cannot_be_searched_says_so(host, fake_karakeep):
    # Karakeep's query language has no escape for '"', so feed:"…" can't name this Feed.
    feeds = fixture("GET_feeds")
    feeds["feeds"][0]["name"] = 'The "Best" Links'
    fake_karakeep.route("/api/v1/feeds", feeds)
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "feed", "feed_id": HN_FEED})

    assert out["error_code"] == "feed_unsearchable"
    assert [r["path"] for r in fake_karakeep.requests] == ["/api/v1/feeds"]


def test_search_query_is_sent_to_karakeep_unchanged(host, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks/search", fixture_name="GET_bookmarks_search_last")
    host.add_instance("Home", fake_karakeep.base_url)
    query = '  #rust -is:archived (list:"to review" or is:fav) "zero cost"  '

    out = host.fetch({"source": "search", "query": query, "include_archived": True})  # no filters to push

    assert "error" not in out
    assert (out["source"], out["source_name"]) == ("search", query.strip())
    assert [i["id"] for i in out["items"]] == ["n5b2v8c4x1z7l3k9j6h0g4fd"]
    (req,) = fake_karakeep.requests
    assert req["path"] == "/api/v1/bookmarks/search"
    assert req["query"]["q"] == query
    assert req["query"]["sortOrder"] == "desc"


def test_search_query_source_without_a_query_asks_for_one(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "search", "query": "   "})

    assert out["error_code"] == "query_unset"
    assert fake_karakeep.requests == []


def test_search_query_follows_the_search_offset_cursor(host, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks/search", fixture_name="GET_bookmarks_search_page1")
    fake_karakeep.route("/api/v1/bookmarks/search", fixture_name="GET_bookmarks_search_last",
                        query={"cursor": "2"})
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"source": "search", "query": "is:link", "include_archived": True})

    assert [i["id"] for i in out["items"]] == [
        "f7q1w4e8r2t6y0u3i5o9p2as", "k8r2v5n1x7c3m9q4w6t0b2da", "n5b2v8c4x1z7l3k9j6h0g4fd"]
    first, second = fake_karakeep.requests
    assert "cursor" not in first["query"]
    assert second["query"]["cursor"] == "2"
    assert second["query"]["q"] == "is:link" and second["query"]["sortOrder"] == "desc"


def test_search_sources_explain_when_karakeep_search_is_not_configured(host, fake_karakeep):
    # Without Meilisearch Karakeep throws "Search functionality is not configured",
    # which production servers mask as a plain 500.
    _serve_feeds_and_search(fake_karakeep)
    fake_karakeep.route("/api/v1/bookmarks/search", status=500, text="Internal server error")
    host.add_instance("Home", fake_karakeep.base_url)

    by_query = host.fetch({"source": "search", "query": "#rust"})
    by_feed = host.fetch({"source": "feed", "feed_id": "__all__"})

    assert by_query["error_code"] == by_feed["error_code"] == "search_unavailable"
    assert "Meilisearch" in by_query["error"]


def test_feed_and_search_headers_default_to_their_source_and_title_overrides(host, fake_karakeep):
    _serve_feeds_and_search(fake_karakeep)
    host.add_instance("Home", fake_karakeep.base_url)

    feed = host.fetch({"source": "feed", "feed_id": HN_FEED, "query": "ignored"})
    search = host.fetch({"source": "search", "query": " is:fav ", "feed_id": HN_FEED})
    custom = host.fetch({"source": "search", "query": "is:fav", "title": " Starred "})

    assert (feed["source"], feed["source_name"], feed["title"]) == ("feed", "Hacker News", "")
    assert (search["source"], search["source_name"], search["title"]) == ("search", "is:fav", "")
    assert custom["title"] == "Starred"
