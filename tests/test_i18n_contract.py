"""karakeep_bookmarks' strings contract (port of Tesserae's tests/test_widget_i18n_contract.py).

Every check takes the widget folder, so the same contract also runs against a temp copy
with a throwaway locale added: proof that a translation is just ``strings/<tag>.json`` plus
a ``locales`` entry, with no code change.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WIDGET = ROOT / "karakeep_bookmarks"
_LITERAL_T_CALLS = re.compile(r'\bt\("([a-zA-Z0-9_]+)",\s*"([^"]*)"(?=\s*[,\)])')
_FORM_SUFFIXES = {"zero", "one", "two", "few", "many", "other", "genitive", "accusative"}
_EDITOR_FIELDS = ("label", "help", "placeholder")
ERROR_CODES = ("core_missing", "instance_missing",
               "list_unset", "list_missing", "tag_unset", "tag_missing",
               "feed_unset", "feed_missing", "feed_unsearchable", "query_unset", "search_unavailable",
               "unreachable", "unauthorized", "forbidden", "not_found", "other")


def _manifest(widget: Path = WIDGET) -> dict:
    return json.loads((widget / "plugin.json").read_text(encoding="utf-8"))


def _strings(locale: str, widget: Path = WIDGET) -> dict[str, str]:
    return json.loads((widget / "strings" / f"{locale}.json").read_text(encoding="utf-8"))


def _client_js(widget: Path = WIDGET) -> str:
    return (widget / "client.js").read_text(encoding="utf-8")


def _editor_keys(widget: Path = WIDGET) -> set[str]:
    return {f"{g}.{o['name']}.{f}" for g in ("cell_options", "settings")
            for o in _manifest(widget).get(g, []) for f in _EDITOR_FIELDS}


# --------------------------------------------------------------------------- checks

def check_manifest_locales_match_shipped_files(widget: Path) -> None:
    declared = _manifest(widget)["locales"]
    assert declared[0] == "en"
    assert len(declared) == len(set(declared))
    assert set(declared) == {p.stem for p in (widget / "strings").glob("*.json")}


def check_english_strings_are_flat_and_non_blank(widget: Path) -> None:
    en = _strings("en", widget)
    assert en and all(isinstance(v, str) and v.strip() for v in en.values())


def check_literal_t_calls_resolve_to_english(widget: Path) -> None:
    calls = _LITERAL_T_CALLS.findall(_client_js(widget))
    assert calls, "no literal t(key, fallback) call in client.js"
    en = _strings("en", widget)
    assert sorted({k for k, _ in calls if k not in en}) == []
    assert sorted({(k, f) for k, f in calls if en[k] != f}) == []


def check_every_english_panel_string_is_used(widget: Path) -> None:
    used = {k for k, _ in _LITERAL_T_CALLS.findall(_client_js(widget))}
    panel = {k for k in _strings("en", widget) if not k.startswith(("cell_options.", "settings."))}
    assert sorted(panel - used) == []


def check_editor_metadata_is_in_english_strings(widget: Path) -> None:
    """Every option label, help and placeholder has an English key with the manifest text."""
    en = _strings("en", widget)
    for group in ("cell_options", "settings"):
        for option in _manifest(widget).get(group, []):
            for field in _EDITOR_FIELDS:
                if field in option:
                    assert en.get(f"{group}.{option['name']}.{field}") == option[field], (group, option["name"], field)


def check_locale_carries_the_english_key_set(widget: Path, locale: str) -> None:
    en_keys, loc_keys = set(_strings("en", widget)), set(_strings(locale, widget))
    invalid = {k for k in loc_keys - en_keys
               if k.rpartition("_")[2] not in _FORM_SUFFIXES or k.rpartition("_")[0] not in en_keys}
    assert sorted(en_keys - loc_keys - _editor_keys(widget)) == [], f"{locale}: missing panel keys"
    assert sorted(invalid) == [], f"{locale}: unknown keys"
    assert all(str(v).strip() for v in _strings(locale, widget).values()), f"{locale}: blank translation"


def check_whole_contract(widget: Path) -> None:
    check_manifest_locales_match_shipped_files(widget)
    check_english_strings_are_flat_and_non_blank(widget)
    check_literal_t_calls_resolve_to_english(widget)
    check_every_english_panel_string_is_used(widget)
    check_editor_metadata_is_in_english_strings(widget)
    for locale in _manifest(widget)["locales"]:
        if locale != "en":
            check_locale_carries_the_english_key_set(widget, locale)


# --------------------------------------------------------------------------- the shipped widget

def test_manifest_locales_match_shipped_files():
    check_manifest_locales_match_shipped_files(WIDGET)


def test_english_strings_are_flat_and_non_blank():
    check_english_strings_are_flat_and_non_blank(WIDGET)


def test_literal_t_calls_resolve_to_english_with_matching_fallback():
    check_literal_t_calls_resolve_to_english(WIDGET)


def test_every_english_panel_string_is_used_by_client_js():
    check_every_english_panel_string_is_used(WIDGET)


def test_every_error_code_fetch_can_return_is_translated_in_client_js():
    used = {k for k, _ in _LITERAL_T_CALLS.findall(_client_js())}
    assert sorted(f"err_{c}" for c in ERROR_CODES if f"err_{c}" not in used) == []


def test_every_karakeep_error_kind_from_the_core_is_a_translated_error_code(host):
    kinds = host.registry.get("karakeep_core").server_module.ERROR_KINDS
    assert sorted(set(kinds) - set(ERROR_CODES)) == []


def test_editor_labels_help_and_placeholders_are_translatable():
    check_editor_metadata_is_in_english_strings(WIDGET)


@pytest.mark.parametrize("locale", [loc for loc in _manifest()["locales"] if loc != "en"])
def test_every_locale_carries_the_english_key_set(locale):
    check_locale_carries_the_english_key_set(WIDGET, locale)


# --------------------------------------------------------------------------- adding a language

def _copy_with_locale(tmp_path: Path, tag: str, strings: dict[str, str]) -> Path:
    """A temp copy of the widget with one more language: a strings file + a locales entry."""
    copy = tmp_path / "karakeep_bookmarks"
    shutil.copytree(WIDGET, copy, ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "strings" / f"{tag}.json").write_text(json.dumps(strings, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest = _manifest(copy)
    manifest["locales"].append(tag)
    (copy / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return copy


def _validate(manifest: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "tools" / "validate_manifest.py"), str(manifest)],
                          capture_output=True, text=True, cwd=ROOT)


def _panel_translation(prefix: str) -> dict[str, str]:
    """Every panel key (editor metadata is optional), fake-translated."""
    return {k: f"{prefix} {v}" for k, v in _strings("en").items()
            if not k.startswith(("cell_options.", "settings."))}


def test_a_new_language_is_only_a_strings_file_and_a_locales_entry(tmp_path):
    strings = _panel_translation("[xx]")
    strings["cell_options.source.label"] = "[xx] Source"           # editor keys are optional extras
    strings["source_feed_one"] = "[xx] Feed: {name}"                # plural/case variants are allowed
    copy = _copy_with_locale(tmp_path, "xx", strings)

    check_whole_contract(copy)
    out = _validate(copy / "plugin.json")
    assert out.returncode == 0, out.stdout + out.stderr
    # Nothing else changed: same client.js and server.py as the shipped widget.
    for name in ("client.js", "server.py"):
        assert (copy / name).read_bytes() == (WIDGET / name).read_bytes()


def test_a_region_locale_tag_is_accepted(tmp_path):
    copy = _copy_with_locale(tmp_path, "pt-BR", _panel_translation("[pt-BR]"))
    check_whole_contract(copy)
    assert _validate(copy / "plugin.json").returncode == 0


def test_a_translation_missing_a_panel_key_breaks_the_contract(tmp_path):
    strings = _panel_translation("[xx]")
    del strings["empty"]
    copy = _copy_with_locale(tmp_path, "xx", strings)
    with pytest.raises(AssertionError, match="missing panel keys"):
        check_whole_contract(copy)


def test_a_translation_with_an_unknown_key_breaks_the_contract(tmp_path):
    copy = _copy_with_locale(tmp_path, "xx", {**_panel_translation("[xx]"), "emptyy": "typo"})
    with pytest.raises(AssertionError, match="unknown keys"):
        check_whole_contract(copy)


def test_a_declared_locale_without_its_strings_file_is_rejected(tmp_path):
    copy = _copy_with_locale(tmp_path, "xx", _panel_translation("[xx]"))
    (copy / "strings" / "xx.json").unlink()
    out = _validate(copy / "plugin.json")
    assert out.returncode == 1 and "xx.json" in out.stdout


def test_readme_explains_how_to_contribute_a_translation():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.partition("\n## Translations\n")[2].partition("\n## ")[0]
    assert section, "README has no '## Translations' section"
    for needle in ("karakeep_bookmarks/strings/", "en.json", '"locales"', "test_i18n_contract.py",
                   "karakeep_core", "Intl"):
        assert needle in section, needle
