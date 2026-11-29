#!/usr/bin/env python3
"""Validate plugin.json files the way Tesserae does before installing them.

Usage:
    python tools/validate_manifest.py [--schema PATH] [plugin.json ...]

With no paths, validates every ``*/plugin.json`` at the repo root. Mirrors
Tesserae's ``app/schema_validation.py`` (Draft 2020-12, ``best_match``) plus the
loader's extra checks (``tesserae_compat`` major 1, ``strings/<tag>.json`` for
each declared locale, locale tag shape). Prints ``ok   <file>`` or
``FAIL <file>: [json.path] message``; exits 1 on any failure.
Needs ``jsonschema>=4.21,<5`` (dev/CI only).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import jsonschema
from jsonschema.exceptions import best_match

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA = ROOT / "tests" / "vendor" / "plugin.schema.json"
LOCALE_RE = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?\Z")


def _loader_checks(manifest: dict, folder: Path) -> str | None:
    compat = str(manifest.get("tesserae_compat", ""))
    if compat.split(".", 1)[0] != "1":
        return f"[tesserae_compat] major must be 1, got {compat!r}"
    for tag in manifest.get("locales") or []:
        if not LOCALE_RE.match(str(tag)):
            return f"[locales] invalid tag {tag!r}"
        path = folder / "strings" / f"{tag}.json"
        try:
            strings = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return f"[locales] {path.relative_to(folder)} unreadable: {exc}"
        if not isinstance(strings, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in strings.items()
        ):
            return f"[locales] {path.relative_to(folder)} must be a flat string map"
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    ap.add_argument("manifests", nargs="*", type=Path)
    args = ap.parse_args(argv)

    schema = json.loads(args.schema.read_text(encoding="utf-8"))
    cls = jsonschema.validators.validator_for(schema)
    cls.check_schema(schema)
    validator = cls(schema)

    paths = args.manifests or sorted(ROOT.glob("*/plugin.json"))
    if not paths:
        print("FAIL no plugin.json found")
        return 1
    bad = 0
    for path in paths:
        try:
            label = path.resolve().relative_to(ROOT)
        except ValueError:
            label = path
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            bad = 1
            print(f"FAIL {label}: [<root>] {exc}")
            continue
        err = best_match(validator.iter_errors(manifest))
        if err is not None:
            where = ".".join(map(str, err.absolute_path)) or "<root>"
            msg = f"[{where}] {err.message}"
        else:
            msg = _loader_checks(manifest, path.parent)
        if msg:
            bad = 1
            print(f"FAIL {label}: {msg}")
        else:
            print(f"ok   {label}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
