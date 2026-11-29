"""Production plugins never read environment variables (spec story 52).

``KARAKEEP_URL`` / ``KARAKEEP_API_KEY`` belong to the opt-in integration tests and
``tools/dev_preview.py`` only. The widget's data access must be auditable from
Tesserae settings and the core-managed Instances alone.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PLUGINS = ("karakeep_core", "karakeep_bookmarks")
ENV_NAMES = {"environ", "environb", "getenv", "getenvb", "putenv", "unsetenv"}


def _env_reads(source: str, filename: str) -> list[str]:
    """``file:line name`` for every way Python code can touch the process environment."""
    hits = []
    for node in ast.walk(ast.parse(source, filename)):
        if isinstance(node, ast.Attribute) and node.attr in ENV_NAMES:
            hits.append(f"{filename}:{node.lineno} .{node.attr}")
        elif isinstance(node, ast.ImportFrom) and node.module in ("os", "posix", "nt"):
            hits += [f"{filename}:{node.lineno} from {node.module} import {a.name}"
                     for a in node.names if a.name in ENV_NAMES or a.name == "*"]
        elif isinstance(node, ast.Name) and node.id in ENV_NAMES:
            hits.append(f"{filename}:{node.lineno} {node.id}")
    return hits


def _plugin_sources() -> list[Path]:
    return sorted(p for pid in PLUGINS for p in (ROOT / pid).rglob("*.py"))


def test_plugins_have_python_sources_to_scan():
    assert {p.parent.name for p in _plugin_sources()} >= set(PLUGINS)


@pytest.mark.parametrize("path", _plugin_sources(), ids=lambda p: str(p.relative_to(ROOT)))
def test_plugin_code_never_reads_environment_variables(path):
    assert _env_reads(path.read_text(encoding="utf-8"), str(path.relative_to(ROOT))) == []


def test_plugin_client_js_never_reads_environment_variables():
    for js in sorted(p for pid in PLUGINS for p in (ROOT / pid).rglob("*.js")):
        assert "process.env" not in js.read_text(encoding="utf-8"), js


@pytest.mark.parametrize("snippet", [
    "import os\nos.environ['KARAKEEP_URL']",
    "import os\nos.environ.get('KARAKEEP_URL')",
    "import os\nos.getenv('KARAKEEP_API_KEY')",
    "from os import environ\n",
    "from os import getenv as g\n",
    "from os import *\n",
])
def test_the_scan_catches_every_spelling_of_an_env_read(snippet):
    assert _env_reads(snippet, "x.py") != []


def test_the_scan_allows_other_os_use():
    assert _env_reads("import os\nos.replace('a', 'b')\nos.chmod('a', 0o600)\n", "x.py") == []
