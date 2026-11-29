"""Seam 2: List/Tag dropdowns (choices_from "lists"/"tags"), called the way the host does:
through karakeep_bookmarks.choices(name, options=<cell's saved options>)."""
from __future__ import annotations


def _choices(host, name, **kw):
    widget = host.registry.get("karakeep_bookmarks").server_module
    with host.app.app_context():
        return widget.choices(name, **kw)


def test_list_dropdown_lists_the_selected_instance_lists(host, fake_karakeep):
    fake_karakeep.route("/api/v1/lists", fixture_name="GET_lists")
    host.add_instance("Other", "http://127.0.0.1:9", api_key="other")
    home = host.add_instance("Home", fake_karakeep.base_url)

    rows = _choices(host, "lists", options={"instance": home, "source": "list"})

    assert rows == [
        {"value": "l3c4d5e6f7g8h9i0j1k2l3mn", "label": "Favourite PDFs"},
        {"value": "l1a2b3c4d5e6f7g8h9i0j1kl", "label": "Reading"},
        {"value": "l2b3c4d5e6f7g8h9i0j1k2lm", "label": "Reading / Rust"},
        {"value": "l4d5e6f7g8h9i0j1k2l3m4no", "label": "Team reading (shared)"},
    ]
    (req,) = fake_karakeep.requests
    assert (req["path"], req["auth"]) == ("/api/v1/lists", "Bearer good-key")


def test_tag_dropdown_lists_tags_by_name_from_the_first_instance_without_options(host, fake_karakeep):
    # Tesserae < 0.514 calls choices(name) without the cell's options.
    fake_karakeep.route("/api/v1/tags", fixture_name="GET_tags")
    host.add_instance("Home", fake_karakeep.base_url)
    host.add_instance("Other", "http://127.0.0.1:9", api_key="other")

    widget = host.registry.get("karakeep_bookmarks").server_module
    with host.app.app_context():
        rows = widget.choices("tags")

    assert [r["label"] for r in rows] == ["programming", "rust", "work in progress"]
    assert rows[1] == {"value": "t1h4n8c2v6x0m3k7q9w5b1ea", "label": "rust"}
    (req,) = fake_karakeep.requests
    assert req["path"] == "/api/v1/tags" and req["query"] == {}


def test_dropdown_explains_when_the_instance_cannot_be_read(host, fake_karakeep):
    fake_karakeep.route("/api/v1/lists", status=403, text="API key is missing required scope: lists:read")
    home = host.add_instance("Home", fake_karakeep.base_url)

    (row,) = _choices(host, "lists", options={"instance": home})

    assert row["note"] is True and row["value"] == ""
    assert "lists:read" in row["label"]


def test_dropdown_explains_when_the_cell_instance_was_removed(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    (row,) = _choices(host, "tags", options={"instance": "gone"})

    assert row["note"] is True and "no longer exists" in row["label"]
    assert fake_karakeep.requests == []


def test_dropdown_says_so_when_the_instance_has_no_tags(host, fake_karakeep):
    fake_karakeep.route("/api/v1/tags", {"tags": [], "nextCursor": None})
    host.add_instance("Home", fake_karakeep.base_url)

    (row,) = _choices(host, "tags", options={})

    assert row["note"] is True and "Home" in row["label"]


def test_feed_dropdown_offers_all_feeds_then_the_instance_feeds(host, fake_karakeep):
    fake_karakeep.route("/api/v1/feeds", fixture_name="GET_feeds")
    home = host.add_instance("Home", fake_karakeep.base_url)

    rows = _choices(host, "feeds", options={"instance": home, "source": "feed"})

    assert rows == [
        {"value": "__all__", "label": "All feeds"},
        {"value": "r1s2t3u4v5w6x7y8z9a0b1cd", "label": "Hacker News"},
        {"value": "r2t3u4v5w6x7y8z9a0b1c2de", "label": "Rust Blog"},
    ]
    (req,) = fake_karakeep.requests
    assert req["path"] == "/api/v1/feeds"
