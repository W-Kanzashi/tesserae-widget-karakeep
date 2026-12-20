"""Test harness: a fake Tesserae host and a fake Karakeep Instance.

- ``host``: a bare Flask app with a fake plugin registry holding the *real*
  ``karakeep_core`` and ``karakeep_bookmarks`` server modules (loaded by path,
  exactly like Tesserae's plugin loader), each with its own temp data dir. The
  core admin blueprint is mounted at ``/plugins/karakeep_core``.
- ``fake_karakeep``: a stdlib HTTP server on 127.0.0.1 that impersonates
  Karakeep's ``/api/v1`` by serving JSON fixtures from ``tests/fixtures`` and
  recording every request it receives.

See tests/README.md for how to write Seam 1 / Seam 2 tests with these.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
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


@pytest.fixture(autouse=True)
def net_guard(monkeypatch):
    """Provide Tesserae's ``app.net_guard`` surface when running offline without the host.

    Everything in the tests lives on 127.0.0.1, which the real guard refuses for public
    requests, so tests mark off-limits origins by adding them to ``net_guard.private``
    (e.g. ``net_guard.private.add(remote_site.base_url)``). They are refused on the first
    request and on every redirect hop, before anything is sent.
    """
    class BlockedURLError(ValueError):
        pass

    private: set[str] = set()

    def _check_operator_url(url: str) -> None:
        import ipaddress
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise BlockedURLError("url must be http(s)")
        try:
            ip = ipaddress.ip_address(parts.hostname.split("%", 1)[0])
        except ValueError:
            return
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise BlockedURLError("host is link-local/metadata")

    def _check_public_url(url: str) -> None:
        _check_operator_url(url)
        parts = urllib.parse.urlsplit(url)
        if f"{parts.scheme}://{parts.netloc}" in private:
            raise BlockedURLError("host is loopback/private")

    class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            _check_public_url(newurl)
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _GuardedRedirects())

    def fetch_bytes(url: str, *, headers: dict[str, str] | None = None,
                    timeout: float = 8.0, max_bytes: int = 5 * 1024 * 1024,
                    allow_local: bool = False) -> tuple[bytes, str]:
        (_check_operator_url if allow_local else _check_public_url)(url)
        req = urllib.request.Request(url, headers=dict(headers or {}))
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            ctype = str(resp.headers.get("Content-Type", "")).split(";", 1)[0].strip().lower()
        if len(raw) > max_bytes:
            raise ValueError(f"response exceeds {max_bytes} byte cap")
        return raw, ctype

    app_mod = sys.modules.get("app")
    if app_mod is None:
        app_mod = ModuleType("app")
        monkeypatch.setitem(sys.modules, "app", app_mod)
    guard_mod = ModuleType("app.net_guard")
    guard_mod.BlockedURLError = BlockedURLError  # type: ignore[attr-defined]
    guard_mod.fetch_bytes = fetch_bytes  # type: ignore[attr-defined]
    guard_mod.assert_operator_url = _check_operator_url  # type: ignore[attr-defined]
    guard_mod.assert_public_url = _check_public_url  # type: ignore[attr-defined]
    guard_mod.private = private  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app.net_guard", guard_mod)
    monkeypatch.setattr(app_mod, "net_guard", guard_mod, raising=False)
    return guard_mod
