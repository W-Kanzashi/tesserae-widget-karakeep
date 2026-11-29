"""karakeep_bookmarks: newest Bookmarks from one Karakeep Instance.

``fetch()`` resolves the cell's Instance through ``karakeep_core`` (via the live
plugin registry; this plugin never stores credentials), asks Karakeep for the
newest Bookmarks and returns a render payload for ``client.js``. It never
raises. The payload carries codes and raw values only (the server has no
locale); ``client.js`` translates and formats them.

Payload (list):
    {"source": "all", "instance": "<Instance name>",
     "items": [{"id", "title", "domain", "type", "created_at"}]}
    ``type`` is the Bookmark Type: "link" | "note" | "image" | "pdf" | "unknown";
    ``domain`` is the link's host (empty for other types); ``created_at`` is ISO.
Payload (demo, before any Instance exists; no network calls):
    the list payload with ``"demo": true`` and ``"instance": ""``.
Payload (failure):
    {"error": "<English fallback>", "error_code": "<code>"}
    codes: core_missing, instance_missing, and the core client's
    error kinds (unreachable, unauthorized, forbidden, not_found, other).
"""
from __future__ import annotations

import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import current_app

CORE_ID = "karakeep_core"
DEFAULT_MAX_ITEMS = 20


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

    try:
        body = core.client_for(instance).get_json("/bookmarks", {
            "limit": DEFAULT_MAX_ITEMS,
            "sortOrder": "desc",
            "includeContent": "false",
        })
    except core.KarakeepError as err:
        return _error(err.kind, err.message)

    raw = body.get("bookmarks") if isinstance(body, dict) else None
    bookmarks = [b for b in raw if isinstance(b, dict)] if isinstance(raw, list) else []
    bookmarks.sort(key=lambda b: str(b.get("createdAt") or ""), reverse=True)
    return {
        "source": "all",
        "instance": instance["name"],
        "items": [_row(b) for b in bookmarks[:DEFAULT_MAX_ITEMS]],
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
