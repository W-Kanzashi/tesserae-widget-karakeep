"""Seam 1: the Show first lines option (1, 2 or 3 lines of the Bookmark itself).

Unlike Show summary, these lines never come from Karakeep's AI summary: they are
the note / asset text or the link's extracted page text (with includeContent=true),
falling back to the link description and then the user note.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from conftest import fixture

ROOT = Path(__file__).resolve().parent.parent


def _page(*bookmarks):
    return {"bookmarks": list(bookmarks), "nextCursor": None}


def _single_link(**content_changes):
    bm = copy.deepcopy(fixture("GET_bookmarks_page1")["bookmarks"][0])
    bm["content"].update(content_changes)
    return bm


def test_show_content_is_an_advanced_select_off_by_default():
    manifest = json.loads((ROOT / "karakeep_bookmarks" / "plugin.json").read_text(encoding="utf-8"))
    option = next(o for o in manifest["cell_options"] if o["name"] == "show_content")
    assert option["type"] == "select"
    assert option["default"] == "off"
    assert option["advanced"] is True
    assert [c["value"] for c in option["choices"]] == ["off", "1", "2", "3"]


def test_off_by_default_does_not_request_or_emit_content(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({})

    assert fake_karakeep.requests[0]["query"]["includeContent"] == "false"
    assert "excerpt_lines" not in out
    assert all("excerpt" not in item for item in out["items"])


@pytest.mark.parametrize("choice", ["off", "0", "4", "", "junk", None, True])
def test_off_or_invalid_choice_keeps_content_off(host, fake_karakeep, choice):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_content": choice})

    assert fake_karakeep.requests[0]["query"]["includeContent"] == "false"
    assert "excerpt_lines" not in out
    assert all("excerpt" not in item for item in out["items"])


@pytest.mark.parametrize("lines", [1, 2, 3])
def test_requested_lines_come_from_the_bookmark_not_its_ai_summary(host, fake_karakeep, lines):
    host.add_instance("Home", fake_karakeep.base_url)
    note_lines = ["Pick up the parcels from the depot",
                  "Bring ID and the collection card",
                  "Closes at 18:00"]

    out = host.fetch({"show_content": str(lines)})

    assert fake_karakeep.requests[0]["query"]["includeContent"] == "true"
    assert out["excerpt_lines"] == lines
    link, note, image = out["items"]
    # Link htmlContent is null in the fixture, so its description is the fallback.
    assert link["excerpt"] == "How iterators, closures and generics get optimised away."
    assert note["excerpt"] == "\n".join(note_lines[:lines])
    assert image["excerpt"] == ""
    assert "summary" not in link and "summary" not in note  # Show summary is separate


def test_link_excerpt_strips_html_and_keeps_the_first_lines_only(host, fake_karakeep):
    html = (
        "<!doctype html><html><head><title>Ignored title</title>"
        "<style>.x { color: red; }</style></head><body>"
        "<script>alert('not content')</script>"
        "<article><p>First &amp; <b>finest</b></p>"
        "<p>Second   line<br>with break</p>"
        "<p>Third line</p><p>Fourth line</p></article></body></html>"
    )
    bm = _single_link(htmlContent=html,
                      description="A short meta description")
    fake_karakeep.route("/api/v1/bookmarks", _page(bm))
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_content": "3"})

    (item,) = out["items"]
    assert item["excerpt"] == "First & finest\nSecond line\nwith break"
    assert "summary" not in item
    assert "AI summary" not in item["excerpt"]


def test_link_excerpt_handles_an_unclosed_head_and_a_stray_title(host, fake_karakeep):
    html = ("<html><head><title>Ignored title</title>"
            "<body><p>First line</p><p>Second line</p></body></html>")
    bm = _single_link(htmlContent=html, description="Meta description")
    fake_karakeep.route("/api/v1/bookmarks", _page(bm))
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_content": "2"})

    assert out["items"][0]["excerpt"] == "First line\nSecond line"


def test_blank_html_falls_back_to_description_then_user_note(host, fake_karakeep):
    with_desc = _single_link(htmlContent="   \n", description="Meta description")
    with_note = _single_link(htmlContent=None, description=None)
    with_note["id"] = "note-fallback"
    with_note["note"] = "Remember this one"
    fake_karakeep.route("/api/v1/bookmarks", _page(with_desc, with_note))
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_content": "1"})

    assert [i["excerpt"] for i in out["items"]] == ["Meta description", "Remember this one"]


def test_asset_pdf_extracted_text_is_used(host, fake_karakeep):
    pdf = copy.deepcopy(fixture("bookmark_pdf"))
    pdf["content"]["content"] = "Abstract line 1\nAbstract line 2\nAbstract line 3\nAbstract line 4"
    fake_karakeep.route("/api/v1/bookmarks", _page(pdf))
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_content": "2"})

    assert out["items"][0]["excerpt"] == "Abstract line 1\nAbstract line 2"


def test_excerpt_is_capped_in_length(host, fake_karakeep):
    note = copy.deepcopy(fixture("bookmark_text"))
    note["content"]["text"] = "x" * 2000
    fake_karakeep.route("/api/v1/bookmarks", _page(note))
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_content": "3"})

    assert len(out["items"][0]["excerpt"]) == 600


def test_count_display_never_requests_content(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"display": "count", "show_content": "3"})

    assert out["display"] == "count"
    assert "excerpt_lines" not in out
    assert all(r["query"].get("includeContent") == "false" for r in fake_karakeep.requests)


def test_summary_toggle_still_works_without_show_content(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"show_summary": True})

    link = out["items"][0]
    assert link["summary"].startswith("A walkthrough of how Rust's zero-cost abstractions")
    assert "excerpt" not in link
    assert "excerpt_lines" not in out
