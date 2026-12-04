"""Test harness: a fake Tesserae host and a fake Karakeep Instance.

- ``host``: a bare Flask app with a fake plugin registry holding the *real*
  ``karakeep_core`` and ``karakeep_bookmarks`` server modules (loaded by path,
  exactly like Tesserae's plugin loader), each with its own temp data dir. The
  core admin blueprint is mounted at ``/plugins/karakeep_core``.
- ``fake_karakeep``: a stdlib HTTP server on 127.0.0.1 that impersonates
  Karakeep's ``/api/v1`` by serving JSON fixtures from ``tests/fixtures`` and
  recording every request it receives.
- ``net_guard``: a stand-in for the host's ``app.net_guard`` (the SSRF guard that
  third-party image downloads go through), installed for every test.

See tests/README.md for how to write Seam 1 / Seam 2 tests with these.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import threading
import time
import types
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parent.parent
STUBS = Path(__file__).resolve().parent / "host_stubs"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOOD_KEY = "good-key"


def fixture(name: str) -> Any:
    """Parsed JSON fixture from tests/fixtures (``.json`` optional)."""
    if not name.endswith(".json"):
        name += ".json"
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def load_server(plugin_id: str):
    """Load <plugin>/server.py the way Tesserae does (plugin_loader._import_server_module)."""
    path = ROOT / plugin_id / "server.py"
    spec = importlib.util.spec_from_file_location(f"_tesserae_plugins.{plugin_id}.server", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # Flask resolves the blueprint template folder via sys.modules
    spec.loader.exec_module(mod)
    return mod


class FakeRegistry:
    """The only registry surface plugins touch: ``.get(id)`` -> plugin or None (missing/disabled)."""

    def __init__(self) -> None:
        self.plugins: dict[str, SimpleNamespace] = {}

    def get(self, plugin_id: str):
        return self.plugins.get(plugin_id)


@pytest.fixture
def host(tmp_path: Path):
    reg = FakeRegistry()
    for pid in ("karakeep_core", "karakeep_bookmarks"):
        data_dir = tmp_path / "data" / pid
        data_dir.mkdir(parents=True)
        reg.plugins[pid] = SimpleNamespace(
            id=pid, path=ROOT / pid, data_dir=data_dir, server_module=load_server(pid),
            manifest=json.loads((ROOT / pid / "plugin.json").read_text(encoding="utf-8")),
        )
    app = Flask("fake_host", template_folder=str(STUBS))  # stub _base.html / _components.html
    app.config.update(TESTING=True, SECRET_KEY="test", PLUGIN_REGISTRY=reg)
    app.register_blueprint(reg.plugins["karakeep_core"].server_module.blueprint(),
                           url_prefix="/plugins/karakeep_core")  # same prefix as the host

    def add_instance(name: str, base_url: str, api_key: str = GOOD_KEY) -> str:
        """Add an Instance through the admin page; return its id."""
        r = app.test_client().post("/plugins/karakeep_core/instances",
                                   data={"name": name, "base_url": base_url, "api_key": api_key})
        assert r.status_code == 302, r.get_data(as_text=True)
        with app.app_context():
            return reg.get("karakeep_core").server_module.list_instances()[-1]["id"]

    def fetch(options: dict | None = None, ctx: dict | None = None, settings: dict | None = None):
        """Call karakeep_bookmarks.fetch() like the composer does (inside an app context)."""
        widget = reg.get("karakeep_bookmarks")
        full_ctx = {"data_dir": str(widget.data_dir), "cell_w": 640, "cell_h": 400,
                    "panel_w": 1200, "panel_h": 800, "preview": False, **(ctx or {})}
        with app.app_context():
            out = widget.server_module.fetch(dict(options or {}), dict(settings or {}), ctx=full_ctx)
        json.dumps(out)  # the payload must be JSON-serialisable
        return out

    with app.app_context():
        pass
    return SimpleNamespace(app=app, client=app.test_client(), registry=reg,
                           add_instance=add_instance, fetch=fetch)


class _Handler(BaseHTTPRequestHandler):
    server: "FakeKarakeep"

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlsplit(self.path)
        self.server.requests.append({
            "method": "GET",
            "path": parsed.path,
            "query": dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)),
            "raw_path": self.path,
            "auth": self.headers.get("Authorization"),
            "user_agent": self.headers.get("User-Agent"),
        })
        query = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
        route = next((r for match, r in self.server.query_routes.get(parsed.path, [])
                      if match.items() <= query.items()), self.server.routes.get(parsed.path))
        if self.server.api_key is not None and \
                self.headers.get("Authorization") != f"Bearer {self.server.api_key}":
            status, body, ctype, delay = 401, "Unauthorized", "text/plain", 0.0
        elif route is None:
            status, body, ctype, delay = 404, "404 Not Found", "text/plain", 0.0
        else:
            status, body, ctype, delay = route
        extra = self.server.headers_for.get(parsed.path, {}) if route is not None else {}
        if delay:
            time.sleep(delay)
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for name, value in extra.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):  # client timed out
            pass

    def log_message(self, *args):  # silence
        pass


class FakeKarakeep(ThreadingHTTPServer):
    """A stdlib Karakeep impersonator. Only requests with ``Bearer <api_key>`` get past auth (401)."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[dict[str, Any]] = []
        self.routes: dict[str, tuple[int, str | bytes, str, float]] = {}
        self.query_routes: dict[str, list[tuple[dict[str, str], tuple[int, str | bytes, str, float]]]] = {}
        self.headers_for: dict[str, dict[str, str]] = {}
        self.api_key = GOOD_KEY
        self.base_url = f"http://127.0.0.1:{self.server_address[1]}"

    def route(self, path: str, body: Any = None, *, fixture_name: str | None = None,
              status: int = 200, text: str | None = None, delay: float = 0.0,
              query: dict[str, str] | None = None,
              raw: bytes | None = None, content_type: str = "application/octet-stream",
              headers: dict[str, str] | None = None) -> None:
        """Serve ``path`` (no query string, e.g. ``/api/v1/bookmarks``).

        Give either a JSON-able ``body``, a ``fixture_name`` from tests/fixtures, a
        plain ``text`` body (served as text/plain, like Karakeep's error bodies), or
        ``raw`` bytes served as ``content_type`` (images, assets).
        With ``query``, serve this only to requests whose query string contains
        those parameters (e.g. ``{"cursor": "2"}`` for a later page); otherwise
        the plain route for ``path`` answers. ``headers`` adds response headers
        (e.g. ``{"Location": ...}`` with ``status=302`` for a redirect).
        """
        if headers:
            self.headers_for[path] = dict(headers)
        if raw is not None:
            response = (status, raw, content_type, delay)
        elif text is not None:
            response = (status, text, "text/plain", delay)
        else:
            payload = fixture(fixture_name) if fixture_name else body
            response = (status, json.dumps(payload), "application/json", delay)
        if query:
            self.query_routes.setdefault(path, []).insert(0, (dict(query), response))
        else:
            self.routes[path] = response


@pytest.fixture
def fake_karakeep():
    srv = FakeKarakeep()
    srv.route("/api/v1/bookmarks", fixture_name="GET_bookmarks_page1")
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def remote_site():
    """Some third-party web host (e.g. a page's og:image server): no auth required,
    records requests like ``fake_karakeep`` so tests can check no API Key leaks to it."""
    srv = FakeKarakeep()
    srv.api_key = None
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


class BlockedURLError(ValueError):
    """Same name and base class as ``app.net_guard.BlockedURLError``."""


class FakeNetGuard(types.ModuleType):
    """Stands in for Tesserae's ``app.net_guard``: ``fetch_bytes`` with the host's
    signature and errors. Everything in the tests lives on 127.0.0.1, which the real
    guard refuses, so here the off-limits addresses are the origins a test adds to
    ``private`` (e.g. ``fake_karakeep.base_url``); they are refused on the first
    request and on every redirect hop, before anything is sent."""

    BlockedURLError = BlockedURLError

    def __init__(self) -> None:
        super().__init__("app.net_guard")
        self.private: set[str] = set()

    def _check(self, url: str) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or f"{parts.scheme}://{parts.netloc}" in self.private:
            raise BlockedURLError("host is loopback/private")

    def fetch_bytes(self, url: str, *, headers: dict[str, str] | None = None, timeout: float = 8.0,
                    max_bytes: int = 5 * 1024 * 1024, allow_local: bool = False) -> tuple[bytes, str]:
        guard = self

        class Redirects(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, hdrs, newurl):
                guard._check(newurl)
                return super().redirect_request(req, fp, code, msg, hdrs, newurl)

        self._check(url)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Redirects())
        with opener.open(urllib.request.Request(url, headers=headers or {}), timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            ctype = str(resp.headers.get("Content-Type", "")).split(";", 1)[0].strip().lower()
        if len(raw) > max_bytes:
            raise ValueError(f"response exceeds {max_bytes} byte cap")
        return raw, ctype


@pytest.fixture(autouse=True)
def net_guard(monkeypatch):
    """The host's SSRF guard as plugins import it (``from app import net_guard``)."""
    guard = FakeNetGuard()
    package = types.ModuleType("app")
    package.net_guard = guard
    monkeypatch.setitem(sys.modules, "app", package)
    monkeypatch.setitem(sys.modules, "app.net_guard", guard)
    return guard


@pytest.fixture
def real_karakeep():
    """The real Instance named by KARAKEEP_URL / KARAKEEP_API_KEY; skips the test when unset.

    Opt-in only (CI never sets them). See tools/devenv.py and tests/README.md.
    """
    from devenv import HOW_TO, real_instance  # tools/ is on pytest's pythonpath

    instance = real_instance()
    if instance is None:
        pytest.skip(f"real-Karakeep integration test: {HOW_TO}")
    return instance


@pytest.fixture(autouse=True)
def _no_proxy(monkeypatch):
    """urllib honours *_proxy env vars; keep test traffic on loopback."""
    for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NO_PROXY", "*")
