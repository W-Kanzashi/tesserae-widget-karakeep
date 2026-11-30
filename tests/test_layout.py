"""Release tarball layout: Tesserae refuses a bundle whose root holds a directory
without plugin.json, so every other root directory must be export-ignored."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _export_ignored(name: str) -> bool:
    out = subprocess.run(["git", "check-attr", "export-ignore", "--", name],
                         capture_output=True, text=True, cwd=ROOT, check=True)
    return out.stdout.strip().endswith(": set")


@pytest.fixture(scope="module", autouse=True)
def _need_git():
    if subprocess.run(["git", "rev-parse"], cwd=ROOT, capture_output=True).returncode != 0:
        pytest.skip("not a git checkout")


def _root_dirs() -> set[str]:
    """Top-level directories git would archive (tracked or new, not .gitignored)."""
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, text=True, cwd=ROOT, check=True)
    return {line.split("/", 1)[0] for line in out.stdout.splitlines() if "/" in line}


def test_every_root_directory_ships_a_plugin_or_is_export_ignored():
    dirs = _root_dirs()
    assert {"karakeep_core", "karakeep_bookmarks", "tests"} <= dirs
    stray = sorted(d for d in dirs
                   if not (ROOT / d / "plugin.json").is_file() and not _export_ignored(d))
    assert stray == []


def test_plugin_folders_ship_and_the_root_has_no_manifest():
    assert not (ROOT / "plugin.json").exists()
    for pid in ("karakeep_core", "karakeep_bookmarks"):
        assert not _export_ignored(pid)
    assert not _export_ignored("LICENSE")
    assert (ROOT / "LICENSE").read_text().lstrip().startswith("GNU AFFERO GENERAL PUBLIC LICENSE")
