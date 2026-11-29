"""karakeep_bookmarks: newest Bookmarks from one Karakeep Instance.

``fetch()`` resolves the cell's Instance through ``karakeep_core`` (via the live
plugin registry; this plugin never stores credentials), maps the cell's Source
(All, Favourites, a List, a Tag, a Feed or "All feeds", a Search Query; see
``_SOURCE_REQUESTS``) to a Karakeep request for the newest Bookmarks and returns
a render payload for ``client.js``. It never raises. The payload carries codes and raw values only (the server has no
locale); ``client.js`` translates and formats them.

Payload (list):
    {"source": "all" | "favourites" | "list" | "tag" | "feed" | "search",
     "source_name": "<List/tag/Feed name, the Search Query; empty for All,
                     Favourites and All feeds>",
     "title": "<Title option, stripped; empty = header from the Source>",
     "instance": "<Instance name>",
     "items": [{"id", "title", "domain", "type", "created_at"}]}
    ``type`` is the Bookmark Type: "link" | "note" | "image" | "pdf" | "unknown";
    ``domain`` is the link's host (empty for other types); ``created_at`` is ISO.
Payload (demo, before any Instance exists; no network calls):
    the list payload with ``"demo": true`` and ``"instance": ""``.
Payload (failure):
    {"error": "<English fallback>", "error_code": "<code>"}
    codes: core_missing, instance_missing, list_unset,
    list_missing, tag_unset, tag_missing, feed_unset, feed_missing,
    feed_unsearchable, query_unset, search_unavailable, and the core client's
    error kinds (unreachable, unauthorized, forbidden, not_found, other).
"""
from __future__ import annotations

import urllib.parse
from datetime import datetime, timedelta, timezone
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

    source = str(options.get("source") or "all")
    if source not in _SOURCE_REQUESTS:
        source = "all"
    client = core.client_for(instance)
    try:
        plan = _SOURCE_REQUESTS[source](core, client, options)
        if "error_code" in plan:
            return plan
        try:
            bookmarks = _bookmarks(client, plan)
        except core.KarakeepError as err:
            # Karakeep without Meilisearch fails every search with a (masked) 500.
            if plan.get("paged") and err.status == 500:
                return _error("search_unavailable",
                              "Search isn't available on this Karakeep (is Meilisearch configured?).")
            raise
    except core.KarakeepError as err:
        return _error(err.kind, err.message)

    bookmarks.sort(key=lambda b: str(b.get("createdAt") or ""), reverse=True)
    return {
        "source": source,
        "source_name": plan.get("name", ""),
        "title": str(options.get("title") or "").strip(),
        "instance": instance["name"],
        "items": [_row(b) for b in bookmarks[:DEFAULT_MAX_ITEMS]],
    }


SEARCH_PAGE_BUDGET = 2  # search pages per fetch: ≤4 s each keeps a cell ≈8 s, inside the 12 s hydration budget


def _bookmarks(client, plan: dict) -> list[dict[str, Any]]:
    """The plan's Bookmarks. A search plan (``"paged"``) follows the numeric offset
    cursor until it has a full page of rows; offsets can shift between requests,
    so rows are de-duplicated by id."""
    params = {**plan.get("params", {}), **BASE_PARAMS}
    rows: dict[str, dict[str, Any]] = {}
    for _ in range(SEARCH_PAGE_BUDGET if plan.get("paged") else 1):
        body = client.get_json(plan["path"], params)
        raw = body.get("bookmarks") if isinstance(body, dict) else None
        for b in raw if isinstance(raw, list) else []:
            if isinstance(b, dict):
                rows.setdefault(str(b.get("id") or len(rows)), b)
        cursor = body.get("nextCursor") if isinstance(body, dict) else None
        if not cursor or len(rows) >= DEFAULT_MAX_ITEMS:
            break
        params = {**params, "cursor": str(cursor)}
    return list(rows.values())


# --------------------------------------------------------------------------- Sources
# Each Source maps the cell's options to one Karakeep listing request:
# ``plan(core, client, options) -> {"path", "params"?, "name"?}`` or an error
# payload; it may raise ``core.KarakeepError``.
# ``name`` is the Source's display name for the header (List/tag/Feed name, the
# Search Query); All/Favourites/All feeds have none (client.js translates them).
# ``paged: True`` marks a search plan (numeric offset cursor, see ``_bookmarks``). Options that belong to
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


def _plan_feed(core, client, options: dict) -> dict:
    """A Feed Source: Karakeep has no feed listing, only search ``feed:"<name>"``.

    The cell stores the Feed id; its current name comes from ``GET /feeds`` so a
    renamed Feed keeps working.
    """
    wanted = str(options.get("feed_id") or "")
    if not wanted:
        return _error("feed_unset", "Choose a Feed in this cell's options.")
    if wanted == core.ALL_FEEDS:
        return _search_plan("source:rss", "")  # every Feed Bookmark (Karakeep ≥ 0.31)
    feeds = client.get_json("/feeds")
    items = feeds.get("feeds") if isinstance(feeds, dict) else None
    found = next((f for f in items or [] if isinstance(f, dict) and str(f.get("id")) == wanted), None)
    if found is None:
        return _error("feed_missing", "This Feed no longer exists. Pick another one in this cell's options.")
    name = str(found.get("name") or "")
    if '"' in name:  # the query language can't escape a quote inside feed:"…"
        return _error("feed_unsearchable", "Karakeep can't search a Feed whose name contains a double quote. Rename the Feed in Karakeep.")
    return _search_plan(f'feed:"{name}"', name)


def _plan_search(core, client, options: dict) -> dict:
    """A Search Query Source: the user's query, in Karakeep's query language, verbatim."""
    query = str(options.get("query") or "")
    if not query.strip():
        return _error("query_unset", "Type a Search Query in this cell's options.")
    return _search_plan(query, query.strip())


def _search_plan(query: str, name: str) -> dict:
    return {"path": "/bookmarks/search", "params": {"q": query}, "name": name, "paged": True}


_SOURCE_REQUESTS = {
    "all": _plan_all,
    "favourites": _plan_favourites,
    "list": _plan_list,
    "tag": _plan_tag,
    "feed": _plan_feed,
    "search": _plan_search,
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
