# Tests

```sh
python -m pip install -r requirements-dev.txt   # Flask, pytest, jsonschema (dev only)
python -m pytest -q                             # offline; no Karakeep needed
python tools/validate_manifest.py               # both plugin.json vs Tesserae's schema
```

Tests exercise the plugins only through the contract Tesserae itself uses and assert on
**returned payloads** and on the **HTTP requests Karakeep received** — never on private
helpers (`_row`, `_load`, …), so refactors don't break them.

## The harness (`conftest.py`)

| Fixture / helper | What it is |
|---|---|
| `host` | A fake Tesserae host: bare Flask app + `FakeRegistry` holding the *real* `karakeep_core` and `karakeep_bookmarks` server modules (loaded by path like the host's loader), each with a temp `data_dir`. Core admin blueprint mounted at `/plugins/karakeep_core`. Templates `_base.html`/`_components.html` are stubs in `host_stubs/`. |
| `host.client` | Flask test client for admin-page requests. |
| `host.add_instance(name, base_url, api_key="good-key") -> id` | Adds an Instance through the admin page (the real POST route). |
| `host.fetch(options, ctx=None, settings=None)` | Calls `karakeep_bookmarks.fetch()` inside an app context with a realistic `ctx` (md cell, the widget's `data_dir`); asserts the payload is JSON-serialisable. Override e.g. `ctx={"cell_w": 180, "cell_h": 180, "fresh": True}`. |
| `host.registry.plugins.pop("karakeep_core")` | Simulates the core being missing/disabled. |
| `fake_karakeep` | A stdlib HTTP server on `127.0.0.1` impersonating one Karakeep Instance. `.base_url`; only `Authorization: Bearer good-key` passes (else 401 `Unauthorized`, text/plain like real Karakeep); unknown paths → 404. By default `/api/v1/bookmarks` serves `fixtures/GET_bookmarks_page1.json`. |
| `fake_karakeep.route(path, body=None, *, fixture_name=None, status=200, text=None, delay=0.0, query=None)` | Serve a path (no query string): a JSON `body`, a fixture by name, or a plain-text error `text`; `delay` seconds for timeout tests. `query={"cursor": "2"}` serves it only to requests carrying those parameters (later pages). |
| `fake_karakeep.requests` | Every request received: `{"method", "path", "query" (dict), "raw_path", "auth", "user_agent"}`. |
| `fixture(name)` | Parsed JSON from `fixtures/` (realistic v0.35 responses; every Bookmark Type, lists, tags, feeds, search, pagination). |

## Seam 1 — `karakeep_bookmarks.fetch()` against the fake Karakeep

```python
def test_favourites_source(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)
    fake_karakeep.route("/api/v1/bookmarks", fixture_name="GET_bookmarks_page2")

    out = host.fetch({"source": "favourites"})

    assert [i["title"] for i in out["items"]] == ["…"]          # the payload
    (req,) = fake_karakeep.requests                              # what Karakeep saw
    assert req["path"] == "/api/v1/bookmarks"
    assert req["query"]["favourited"] == "true"
```

Error paths: `fake_karakeep.route(path, status=404, text="List not found")`, a wrong key
(`host.add_instance(..., api_key="bad")`), a closed port for "unreachable", or
`delay=` longer than the client timeout. Expected values come from the fixtures/spec,
never recomputed the way the code does it.

## Seam 2 — `karakeep_core`'s public surface

- Admin page through `host.client` (`POST /plugins/karakeep_core/instances`, `GET /plugins/karakeep_core/`); check the rendered HTML and `instances.json` in `host.registry.get("karakeep_core").data_dir`.
- Public functions (`list_instances`, `get_instance`, `choices`, `KarakeepClient`/`KarakeepError`, `client_for`) via `host.registry.get("karakeep_core").server_module`, inside `with host.app.app_context():` when they read the data dir from the registry. Widget-side `choices()` must be called through `karakeep_bookmarks` (that is what the host calls).

## Other suites

- `test_manifests.py` — schema + loader checks via `tools/validate_manifest.py` (vendored schema in `vendor/`).
- `test_i18n_contract.py` — port of Tesserae's widget i18n contract: every literal `t("key", "Fallback")` in `client.js` matches `strings/en.json`, every panel string is used, every `error_code` is translated.
- `test_layout.py` — every root directory either has `plugin.json` or is `export-ignore`d (Tesserae refuses the release tarball otherwise).

`client.js` is presentational and not unit-tested; check it with Tesserae's dev preview
(`/_test/render?plugin=karakeep_bookmarks&size=xs|sm|md|lg`).
