"""karakeep_bookmarks' strings contract (port of Tesserae's tests/test_widget_i18n_contract.py)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

WIDGET = Path(__file__).resolve().parent.parent / "karakeep_bookmarks"
_LITERAL_T_CALLS = re.compile(r'\bt\("([a-zA-Z0-9_]+)",\s*"([^"]*)"(?=\s*[,\)])')
_FORM_SUFFIXES = {"zero", "one", "two", "few", "many", "other", "genitive", "accusative"}
ERROR_CODES = ("core_missing", "not_configured", "instance_missing",
               "list_unset", "list_missing", "tag_unset", "tag_missing",
               "feed_unset", "feed_missing", "feed_unsearchable", "query_unset", "search_unavailable",
               "unreachable", "unauthorized", "forbidden", "not_found", "other")


def _manifest() -> dict:
    return json.loads((WIDGET / "plugin.json").read_text(encoding="utf-8"))


def _strings(locale: str) -> dict[str, str]:
    return json.loads((WIDGET / "strings" / f"{locale}.json").read_text(encoding="utf-8"))


def _client_js() -> str:
    return (WIDGET / "client.js").read_text(encoding="utf-8")


def test_manifest_locales_match_shipped_files():
    declared = _manifest()["locales"]
    assert declared[0] == "en"
    assert len(declared) == len(set(declared))
    assert set(declared) == {p.stem for p in (WIDGET / "strings").glob("*.json")}


def test_english_strings_are_flat_and_non_blank():
    en = _strings("en")
    assert en and all(isinstance(v, str) and v.strip() for v in en.values())


def test_literal_t_calls_resolve_to_english_with_matching_fallback():
    calls = _LITERAL_T_CALLS.findall(_client_js())
    assert calls, "no literal t(key, fallback) call in client.js"
    en = _strings("en")
    assert sorted({k for k, _ in calls if k not in en}) == []
    assert sorted({(k, f) for k, f in calls if en[k] != f}) == []


def test_every_english_panel_string_is_used_by_client_js():
    used = {k for k, _ in _LITERAL_T_CALLS.findall(_client_js())}
    panel = {k for k in _strings("en") if not k.startswith(("cell_options.", "settings."))}
    assert sorted(panel - used) == []


def test_every_error_code_fetch_can_return_is_translated_in_client_js():
    used = {k for k, _ in _LITERAL_T_CALLS.findall(_client_js())}
    assert sorted(f"err_{c}" for c in ERROR_CODES if f"err_{c}" not in used) == []


def test_editor_labels_are_translatable():
    en = _strings("en")
    for option in _manifest().get("cell_options", []):
        assert en.get(f"cell_options.{option['name']}.label") == option["label"]


@pytest.mark.parametrize("locale", [loc for loc in _manifest()["locales"] if loc != "en"])
def test_every_locale_carries_the_english_key_set(locale):
    en_keys, loc_keys = set(_strings("en")), set(_strings(locale))
    editor_keys = {f"{g}.{o['name']}.{f}" for g in ("cell_options", "settings")
                   for o in _manifest().get(g, []) for f in ("label", "help", "placeholder")}
    invalid = {k for k in loc_keys - en_keys
               if k.rpartition("_")[2] not in _FORM_SUFFIXES or k.rpartition("_")[0] not in en_keys}
    assert not (en_keys - loc_keys - editor_keys) and not invalid
    assert all(str(v).strip() for v in _strings(locale).values())
