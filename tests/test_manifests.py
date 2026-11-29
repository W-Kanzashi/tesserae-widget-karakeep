"""Both plugin manifests are valid for Tesserae (schema + the loader's extra checks)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGINS = ("karakeep_core", "karakeep_bookmarks")


def _manifest(pid: str) -> dict:
    return json.loads((ROOT / pid / "plugin.json").read_text(encoding="utf-8"))


def test_validator_accepts_both_manifests():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "validate_manifest.py")],
                         capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == 0, out.stdout + out.stderr
    for pid in PLUGINS:
        assert f"ok   {pid}/plugin.json" in out.stdout


def test_validator_rejects_a_data_plugin_with_locales(tmp_path):
    bad = tmp_path / "bad" / "plugin.json"
    bad.parent.mkdir()
    bad.write_text(json.dumps({**_manifest("karakeep_core"), "locales": ["en"]}))
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "validate_manifest.py"), str(bad)],
                         capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == 1
    assert "FAIL" in out.stdout


def test_core_is_a_data_plugin_and_bookmarks_a_widget():
    core, widget = _manifest("karakeep_core"), _manifest("karakeep_bookmarks")
    assert core["kind"] == "data"
    assert widget["kind"] == "widget"
    assert widget["supports"]["sizes"] == ["xs", "sm", "md", "lg"]
    for m in (core, widget):
        assert m["tesserae_compat"] == "1.x"
        assert set(m["requires"]) == {"network:*", "settings:plugin"}
    assert core["version"] == widget["version"]


def test_every_widget_locale_has_a_flat_strings_file_english_first():
    widget = _manifest("karakeep_bookmarks")
    assert widget["locales"][0] == "en"
    for tag in widget["locales"]:
        strings = json.loads((ROOT / "karakeep_bookmarks" / "strings" / f"{tag}.json").read_text())
        assert strings and all(isinstance(k, str) and isinstance(v, str) for k, v in strings.items())


def test_feed_and_search_query_sources_are_offered_with_their_own_options():
    options = {o["name"]: o for o in _manifest("karakeep_bookmarks")["cell_options"]}
    assert {"feed", "search"} <= {c["value"] for c in options["source"]["choices"]}
    assert options["feed_id"]["type"] == "select"
    assert options["feed_id"]["choices_from"] == "feeds"
    assert options["feed_id"]["show_if"] == {"source": "feed"}
    assert options["query"]["type"] == "string"
    assert options["query"]["show_if"] == {"source": "search"}


def test_bookmarks_payload_is_per_placement():
    # fetch() shapes its payload to the cell (xs Count, thumbnails md/lg only), so the
    # composer must not share one fetch or last-good fallback between placements.
    assert _manifest("karakeep_bookmarks")["render"]["per_placement"] is True
