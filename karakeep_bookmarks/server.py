"""karakeep_bookmarks: newest Bookmarks from one Karakeep Instance.

``fetch()`` resolves the cell's Instance through ``karakeep_core`` (via the live
plugin registry; this plugin never stores credentials), maps the cell's Source
(All, Favourites, a List, a Tag; see ``_SOURCE_REQUESTS``) to a Karakeep request
for the newest Bookmarks and returns a render payload for ``client.js``. It never
raises. The payload carries codes and raw values only (the server has no
locale); ``client.js`` translates and formats them.

Payload (list):
    {"source": "all" | "favourites" | "list" | "tag",
     "source_name": "<List/tag name; empty for All/Favourites>",
     "title": "<Title option, stripped; empty = header from the Source>",
     "instance": "<Instance name>",
     "items": [{"id", "title", "domain", "type", "created_at"}]}
    ``type`` is the Bookmark Type: "link" | "note" | "image" | "pdf" | "unknown";
    ``domain`` is the link's host (empty for other types); ``created_at`` is ISO.
Payload (stale; a Karakeep error after an earlier success, see ``_cached``):
    the last good list payload plus
    ``"stale": {"age_s": <seconds since that fetch>, "error_code": "<why>"}``.
Payload (demo, before any Instance exists; no network calls):
    the list payload with ``"demo": true`` and ``"instance": ""``.
Payload (failure):
    {"error": "<English fallback>", "error_code": "<code>"}
    codes: core_missing, instance_missing, list_unset,
    list_missing, tag_unset, tag_missing, and the core client's
    error kinds (unreachable, unauthorized, forbidden, not_found, other).
    Only the core client's kinds fall back to a stale payload; configuration
    errors always show their card.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flask import current_app

CORE_ID = "karakeep_core"
DEFAULT_MAX_ITEMS = 20
BASE_PARAMS = {"limit": DEFAULT_MAX_ITEMS, "sortOrder": "desc", "includeContent": "false"}


def _core():
    """karakeep_core's server module, looked up per call (it may be disabled or replaced)."""
    plugin = current_app.config["PLUGIN_REGISTRY"].get(CORE_ID)
    return plugin.server_module if plugin is not None and plugin.server_module is not None else None


def _error(code: str, message: str) -> dict[str, str]:
    return {"error": message, "error_code": code}


def choices(name: str, options: dict | None = None) -> list[dict[str, Any]]:
    """Dropdown rows for ``choices_from`` options; delegated to karakeep_core."""
    core = _core()
    if core is None:
        return [{"value": "", "label": "Karakeep Core is not installed or is disabled.", "note": True}]
    fn = getattr(core, "choices", None)
    return list(fn(name, options or {})) if callable(fn) else []


def fetch(options: dict, settings: dict, *, ctx: dict) -> dict:
    core = _core()
    if core is None:
        return _error("core_missing", "Karakeep Core is not installed or is disabled.")
    instances = core.list_instances()
    if not instances:
        return _demo_payload()
    wanted = str(options.get("instance") or "")
    # Empty/missing id = first Instance; an unknown id is an error, never a fallback.
    instance = core.get_instance(wanted or instances[0]["id"])
    if instance is None:
        return _error("instance_missing", "This Karakeep Instance no longer exists.")
    return _cached(ctx, options, instance["id"], lambda: _fetch_bookmarks(core, instance, options))


def _fetch_bookmarks(core, instance: dict, options: dict) -> dict:
    """One live fetch for a resolved Instance: a list payload or an error payload."""
    source = str(options.get("source") or "all")
    if source not in _SOURCE_REQUESTS:
        source = "all"
    client = core.client_for(instance)
    try:
        plan = _SOURCE_REQUESTS[source](core, client, options)
        if "error_code" in plan:
            return plan
        body = client.get_json(plan["path"], {**plan.get("params", {}), **BASE_PARAMS})
    except core.KarakeepError as err:
        return _error(err.kind, err.message)

    raw = body.get("bookmarks") if isinstance(body, dict) else None
    bookmarks = [b for b in raw if isinstance(b, dict)] if isinstance(raw, list) else []
    bookmarks.sort(key=lambda b: str(b.get("createdAt") or ""), reverse=True)
    return {
        "source": source,
        "source_name": plan.get("name", ""),
        "title": str(options.get("title") or "").strip(),
        "instance": instance["name"],
        "items": [_row(b) for b in bookmarks[:DEFAULT_MAX_ITEMS]],
    }


# --------------------------------------------------------------------------- Refresh & resilience
# The last good payload of every cell is persisted in the widget's data dir
# (``cache_<key>.json``, atomic write), whatever the Refresh option. The key hashes
# the resolved Instance id, the size name and this widget's own cell options
# (from plugin.json, minus ``refresh``); never the API Key or host-injected options.
# Refresh "dashboard" (default) fetches on every render; "5"/"15"/"60" minutes
# serve the cached payload within that TTL unless Tesserae passes ``ctx["fresh"]``.
# When a fetch fails with a Karakeep error (``_STALE_OK``) and a payload is cached,
# that payload is served with ``"stale": {"age_s", "error_code"}``. Configuration
# errors (core/Instance removed, List/Tag unset or missing, ...) are never hidden
# behind old data, so a removed Instance always shows its error card.

REFRESH_MINUTES = {"dashboard": 0, "5": 5, "15": 15, "60": 60}
_STALE_OK = frozenset({"unreachable", "unauthorized", "forbidden", "not_found", "other"})
_OWN_OPTIONS = tuple(
    o["name"] for o in json.loads((Path(__file__).with_name("plugin.json")).read_text(encoding="utf-8"))
    .get("cell_options", []) if o.get("name") != "refresh"
)


def _cached(ctx: dict, options: dict, instance_id: str, live) -> dict:
    path = _cache_path(ctx, options, instance_id)
    cached = _read_cache(path)
    now = time.time()
    ttl = REFRESH_MINUTES.get(str(options.get("refresh") or "dashboard"), 0) * 60
    if cached and ttl and not ctx.get("fresh") and 0 <= now - cached["fetched_at"] < ttl:
        return cached["payload"]
    payload = live()
    if "error" not in payload:
        _write_cache(path, {"fetched_at": now, "payload": payload})
        return payload
    if cached and payload.get("error_code") in _STALE_OK:
        age = max(0, int(now - cached["fetched_at"]))
        return {**cached["payload"], "stale": {"age_s": age, "error_code": payload["error_code"]}}
    return payload


def _size_name(ctx: dict) -> str:
    """The client's size rule (longer side <=200 xs, <=400 sm, <=700 md, else lg)."""
    try:
        side = max(int(ctx.get("cell_w") or 0), int(ctx.get("cell_h") or 0))
    except (TypeError, ValueError):
        side = 0
    if side <= 0:
        return "md"
    return "xs" if side <= 200 else "sm" if side <= 400 else "md" if side <= 700 else "lg"


def _cache_path(ctx: dict, options: dict, instance_id: str) -> Path | None:
    data_dir = ctx.get("data_dir")
    if not data_dir:
        return None
    key = json.dumps({"instance": instance_id, "size": _size_name(ctx),
                      "options": {k: options.get(k) for k in _OWN_OPTIONS if k != "instance"}},
                     sort_keys=True, default=str)
    return Path(data_dir) / f"cache_{hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]}.json"


def _read_cache(path: Path | None) -> dict | None:
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (isinstance(data, dict) and isinstance(data.get("payload"), dict)
            and isinstance(data.get("fetched_at"), (int, float))):
        return data
    return None


def _write_cache(path: Path | None, data: dict) -> None:
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)  # atomic: concurrent renders never read half a file
    except OSError:
        pass  # a read-only data dir only costs resilience, never the render


# --------------------------------------------------------------------------- Sources
# Each Source maps the cell's options to one Karakeep listing request:
# ``plan(core, client, options) -> {"path", "params"?, "name"?}`` or an error
# payload; it may raise ``core.KarakeepError``.
# ``name`` is the Source's display name for the header (List name, tag name);
# All/Favourites have none (client.js translates them). Options that belong to
# other Sources are ignored (``show_if`` keeps hidden values).

def _plan_all(core, client, options: dict) -> dict:
    return {"path": "/bookmarks"}


def _plan_favourites(core, client, options: dict) -> dict:
    return {"path": "/bookmarks", "params": {"favourited": "true"}}


def _plan_list(core, client, options: dict) -> dict:
    return _plan_collection(core, client, "list", options.get("list_id"))


def _plan_tag(core, client, options: dict) -> dict:
    return _plan_collection(core, client, "tag", options.get("tag_id"))


def _plan_collection(core, client, kind: str, wanted: Any) -> dict:
    """A List or Tag Source: look up its name (header), then list its Bookmarks.

    The lookup doubles as the existence check: an unknown List 404s everywhere,
    but an unknown Tag's bookmarks come back 200 + empty, so only ``/tags/{id}`` tells.
    """
    noun = kind.capitalize()
    if not str(wanted or ""):
        return _error(f"{kind}_unset", f"Choose a {noun} in this cell's options.")
    quoted = urllib.parse.quote(str(wanted), safe="")
    try:
        found = client.get_json(f"/{kind}s/{quoted}")
    except core.KarakeepError as err:
        if err.kind == "not_found":
            return _error(f"{kind}_missing", f"This {noun} no longer exists. Pick another one in this cell's options.")
        raise
    name = str(found.get("name") or "") if isinstance(found, dict) else ""
    return {"path": f"/{kind}s/{quoted}/bookmarks", "name": name}


_SOURCE_REQUESTS = {
    "all": _plan_all,
    "favourites": _plan_favourites,
    "list": _plan_list,
    "tag": _plan_tag,
}


def _row(bookmark: dict[str, Any]) -> dict[str, str]:
    content = bookmark.get("content") if isinstance(bookmark.get("content"), dict) else {}
    ctype = content.get("type")
    if ctype == "link":
        btype = "link"
    elif ctype == "text":
        btype = "note"
    elif ctype == "asset":
        btype = {"image": "image", "pdf": "pdf"}.get(str(content.get("assetType")), "unknown")
    else:
        btype = "unknown"
    url = str(content.get("url") or "") if btype == "link" else ""
    return {
        "id": str(bookmark.get("id") or ""),
        "title": _display_title(bookmark, content, url),
        "domain": _domain(url),
        "type": btype,
        "created_at": str(bookmark.get("createdAt") or ""),
    }


def _display_title(bookmark: dict, content: dict, url: str) -> str:
    """Bookmark title -> link title -> first line of a Note -> asset file name -> URL."""
    candidates = [bookmark.get("title"), content.get("title")]
    text = content.get("text")
    if isinstance(text, str):
        candidates.append(next((ln.strip() for ln in text.splitlines() if ln.strip()), ""))
    candidates += [content.get("fileName"), url]
    return next((c.strip() for c in candidates if isinstance(c, str) and c.strip()), "")


def _domain(url: str) -> str:
    try:
        netloc = urllib.parse.urlsplit(url).netloc
    except ValueError:
        return ""
    netloc = netloc.rsplit("@", 1)[-1].lower()
    return netloc[4:] if netloc.startswith("www.") else netloc


# --------------------------------------------------------------------------- demo
# Shown before any Instance exists so the cell previews well in the editor and catalog.
# (Bookmark Type, title, domain, minutes ago)
_DEMO_BOOKMARKS = (
    ("link", "The Grug Brained Developer", "grugbrain.dev", 25),
    ("note", "Ideas for the weekend trip", "", 3 * 60),
    ("link", "Self-hosting your bookmarks with Karakeep", "karakeep.app", 9 * 60),
    ("image", "Whiteboard sketch - sprint planning.png", "", 26 * 60),
    ("pdf", "Router manual (RT-AX58U).pdf", "", 3 * 24 * 60),
    ("link", "How SQLite scales read concurrency", "fly.io", 6 * 24 * 60),
    ("note", "Books to read next", "", 12 * 24 * 60),
    ("link", "A visual guide to CSS grid", "css-tricks.com", 40 * 24 * 60),
)


def _demo_payload() -> dict[str, Any]:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    return {
        "source": "all",
        "instance": "",
        "demo": True,
        "items": [
            {
                "id": f"demo-{n}",
                "title": title,
                "domain": domain,
                "type": btype,
                "created_at": (now - timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z"),
            }
            for n, (btype, title, domain, minutes) in enumerate(_DEMO_BOOKMARKS, 1)
        ],
    }
