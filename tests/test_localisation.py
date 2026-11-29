"""Localisation of the karakeep_bookmarks panel: every visible word comes from strings/,
ages and counts are formatted by Intl in ``ctx.locale``.

The render checks run client.js in node with a fake shadow root (skipped without node).
They use a marking translator (``t(key) -> «key»``) so any English text that bypasses
``t()`` shows up in the rendered text.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WIDGET = ROOT / "karakeep_bookmarks"
HARNESS = Path(__file__).resolve().parent / "render_client.mjs"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed (client.js render checks)")

EN = json.loads((WIDGET / "strings" / "en.json").read_text(encoding="utf-8"))
PANEL_EN = {k: v for k, v in EN.items() if not k.startswith(("cell_options.", "settings."))}


def _render(*cases: dict) -> list[str]:
    payload = json.dumps({"client": str(WIDGET / "client.js"), "cases": list(cases)})
    out = subprocess.run([NODE, str(HARNESS)], input=payload, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _visible_text(markup: str) -> str:
    markup = re.sub(r"<style>.*?</style>", " ", markup, flags=re.S)
    text = html.unescape(re.sub(r"<[^>]+>", " ", markup))
    return text


def _untranslated(text: str) -> str:
    """The rendered text minus what came out of the marking translator («key»)."""
    return re.sub(r"«[^»]*»", " ", text)


def _iso(minutes_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")


def _list_payload(**extra) -> dict:
    return {"display": "list", "source": "all", "instance": "i1", "title": "", **extra,
            "items": [
                {"id": "a", "title": "Bookmark A", "domain": "example.com", "type": "link", "created_at": _iso(90)},
                {"id": "b", "title": "Bookmark B", "domain": "", "type": "note", "created_at": _iso(3 * 24 * 60)},
                {"id": "c", "title": "Bookmark C", "domain": "", "type": "image", "created_at": _iso(10)},
                {"id": "d", "title": "Bookmark D", "domain": "", "type": "pdf", "created_at": _iso(5)},
            ]}


# --------------------------------------------------------------------------- demo payload

def test_demo_bookmark_titles_have_english_strings(host):
    """The demo shown before any Instance exists is translatable: one key per demo title."""
    out = host.fetch({})
    assert out["demo"] is True
    for item in out["items"]:
        n = item["id"].removeprefix("demo-")
        assert EN.get(f"demo_title_{n}") == item["title"]


@needs_node
def test_demo_titles_are_rendered_through_t(host):
    demo = host.fetch({})
    (markup,) = _render({"locale": "de", "data": demo, "translate": "mark"})
    text = _visible_text(markup)
    for item in demo["items"]:
        assert item["title"] not in text
        assert f"«demo_title_{item['id'].removeprefix('demo-')}»" in text


# --------------------------------------------------------------------------- nothing bypasses t()

STATES = {
    "list": _list_payload(),
    "demo-list": {**_list_payload(), "demo": True, "instance": ""},
    "stale": {**_list_payload(), "stale": {"age_s": 7200, "error_code": "unreachable"}},
    "favourites": {**_list_payload(), "source": "favourites"},
    "all-feeds": {**_list_payload(), "source": "feed", "source_name": ""},
    "feed": {**_list_payload(), "source": "feed", "source_name": "HN"},
    "empty": {**_list_payload(), "items": []},
    "count": {"display": "count", "source": "all", "instance": "i1", "count": 1234, "capped": False},
    "count-capped": {"display": "count", "source": "all", "instance": "i1", "count": 500, "capped": True},
    **{f"error-{c}": {"error": "English fallback", "error_code": c}
       for c in ("core_missing", "instance_missing", "list_unset", "list_missing", "tag_unset",
                 "tag_missing", "feed_unset", "feed_missing", "feed_unsearchable", "query_unset",
                 "search_unavailable", "unreachable", "unauthorized", "forbidden", "not_found", "other")},
}


@needs_node
@pytest.mark.parametrize("size", ["xs", "md"])
def test_no_english_panel_string_bypasses_t(size):
    names = list(STATES)
    rendered = _render(*({"locale": "de", "size": size, "data": STATES[n], "translate": "mark"} for n in names))
    for name, markup in zip(names, rendered):
        text = _untranslated(_visible_text(markup))
        leaked = sorted(v for v in PANEL_EN.values() if len(v) > 3 and re.search(rf"\b{re.escape(v)}\b", text))
        assert leaked == [], (name, leaked)
        assert "English fallback" not in text, name


# --------------------------------------------------------------------------- Intl with ctx.locale

@needs_node
def test_counts_use_the_panel_locale():
    count = STATES["count"]
    capped = STATES["count-capped"]
    de, en, fr_capped = _render(
        {"locale": "de", "data": count, "translate": "english"},
        {"locale": "en", "data": count, "translate": "english"},
        {"locale": "fr", "data": {**capped, "count": 1500}, "translate": "english"},
    )
    assert ">1.234<" in de
    assert ">1,234<" in en
    assert "1 500+" in fr_capped or "1 500+" in fr_capped


@needs_node
def test_relative_ages_and_stale_age_use_the_panel_locale():
    de, en = _render(
        {"locale": "de", "data": STATES["stale"], "translate": "english"},
        {"locale": "en", "data": STATES["stale"], "translate": "english"},
    )
    de_text, en_text = _visible_text(de), _visible_text(en)
    assert "ago" in en_text and "ago" not in de_text
    assert "vor" in de_text
    # Same Intl formatter in both: German says "vor 3 T." where English says "3d ago".
    assert de_text != en_text


def test_client_js_formats_with_intl_in_ctx_locale_only():
    """Static guard: every Intl formatter gets the panel locale, no implicit-locale helpers."""
    js = (WIDGET / "client.js").read_text(encoding="utf-8")
    ctors = re.findall(r"new Intl\.(\w+)\(\s*([^,)\s]+)", js)
    assert ctors, "client.js formats nothing with Intl"
    assert {arg for _, arg in ctors} == {"locale"}
    assert re.search(r"const locale = ctx\?\.locale\b", js)
    assert not re.search(r"\.toLocale(?:Date|Time)?String\(\s*\)", js)
    assert not re.search(r"\.toFixed\(|toUTCString|toDateString", js)


def test_copy_says_karakeep_instance_not_server():
    # GLOSSARY: a Karakeep Instance; "server" is on the avoid list.
    manifest = json.loads((WIDGET / "plugin.json").read_text(encoding="utf-8"))
    help_texts = [o.get("help", "") for o in manifest["cell_options"]]
    for text in [*EN.values(), *help_texts]:
        assert "Karakeep server" not in text, text
