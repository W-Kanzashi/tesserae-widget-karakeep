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
- `test_no_env_reads.py` — scans `karakeep_core/` and `karakeep_bookmarks/` (AST) and fails on any `os.environ`/`getenv`/`from os import environ`… The production plugins read only Tesserae settings and core-managed Instances.
- `test_dev_tooling.py` — checks the real-data tooling below offline, by pointing the variables at the fake Karakeep in a subprocess.

## Real data (dev only): `KARAKEEP_URL` / `KARAKEEP_API_KEY`

Point these at a Karakeep you own (base URL with or without `/api/v1`; an API key from
*User settings → API keys*). They are read **only** by `tools/devenv.py`, i.e. by the
integration tests and the dev preview helper — never by plugin code. CI never sets them.

```sh
export KARAKEEP_URL=https://karakeep.example KARAKEEP_API_KEY=ak2_…
```

### Integration tests (Seam 1 against the real Instance)

```sh
python -m pytest -q -m integration     # only the real-Instance tests
python -m pytest -q                    # everything; integration tests included when the vars are set
```

`tests/test_integration_real.py` drives `karakeep_bookmarks.fetch()` through the same
`host` harness, with the Instance added from the variables (fixture `real_karakeep`). Real
data is unknown, so they assert the payload contract (keys, Bookmark Types, newest-first,
`unauthorized` for a bad key, the Instance dropdown), not fixture values. They are
read-only. Without both variables they are **skipped** (`-rs` shows the reason). Add a test
there whenever a new Source or option should be checked against a real server.

### Dev preview helper (`tools/dev_preview.py`)

Payloads only, no Tesserae needed — runs the real plugin modules in a throwaway host and
prints what `fetch()` returns at each size (xs 180×180, sm 380×240, md 640×400, lg 1200×800):

```sh
python tools/dev_preview.py                                   # all four sizes
python tools/dev_preview.py --size lg --opts '{"source": "all"}'  # one size, with cell options
```

Rendered cells, with `client.js` — against a local Tesserae dev host:

```sh
python tools/dev_preview.py --tesserae-data-root ~/tesserae/data   # Tesserae's data root ($TESSERAE_DATA_ROOT or <repo>/data)
tesserae --dev                                                   # then open the printed URLs
```

This adds (or reuses, matched by base URL) an Instance named `Dev (KARAKEEP_URL)` in that
host's `karakeep_core` data dir through the core's own admin route, and prints one
`http://127.0.0.1:8765/_test/render?plugin=karakeep_bookmarks&size=<xs|sm|md|lg>&opts=…` URL per
size with the cell's `instance` set to it (`--host` changes the base URL; `--opts`/`--size`
as above). Add `&locale=fr`, `&theme=dark` or `&fresh=1` to a URL to vary the render. The
plugins must be installed/symlinked into that Tesserae (`plugins/karakeep_core`,
`plugins/karakeep_bookmarks`). Exits 2 with a hint when the variables are unset.

### Prototype page (`tools/prototype/`, no Tesserae server)

Every theme side by side, with the cell options as toggles. Needs [Bun](https://bun.sh) and a
Tesserae checkout (only its files are read; nothing of Tesserae runs but `composer.js` in the page):

```sh
TESSERAE_DIR=~/path/to/tesserae bun tools/prototype/server.ts   # http://127.0.0.1:4321/
```

Each preview is Tesserae's own cell markup (`templates/compose.html`), mounted by its real
`static/composer.js` with its Spectra tokens/themes, styles, Phosphor icons and bundled fonts,
all served from `TESSERAE_DIR` unchanged; the theme and style lists are read from its
stylesheets. `client.js` and `strings/` come from this repo and the page reloads itself when
they change. Data is sample payloads in `fetch()`'s shape (`tools/prototype/sample.ts`): no
Karakeep, no `server.py`. It shows the browser rendering, not the dithered e-ink frame.

`client.js` is presentational and not unit-tested; check it with Tesserae's dev preview
(`/_test/render?plugin=karakeep_bookmarks&size=xs|sm|md|lg`), with real data via
`tools/dev_preview.py` (above).
