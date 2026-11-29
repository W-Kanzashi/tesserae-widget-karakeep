"""karakeep_bookmarks: newest Bookmarks from one Karakeep Instance.

``fetch()`` resolves the cell's Instance through ``karakeep_core`` (via the live
plugin registry; this plugin never stores credentials), maps the cell's Source
(All, Favourites, a List, a Tag, a Feed or "All feeds", a Search Query; see
``_SOURCE_REQUESTS``) to a Karakeep request for the newest Bookmarks, applies the cell's filters (Types,
Since, Include archived; see ``Filters``) up to Max items (``fetch_filtered``)
and returns a render payload for ``client.js``. It never raises. The payload carries codes and raw values only (the server has no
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

import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import current_app

CORE_ID = "karakeep_core"
DEFAULT_MAX_ITEMS = 20
MAX_ITEMS_CAP = 100
PAGE_SIZE = 100  # Karakeep's largest page
BASE_PARAMS = {"sortOrder": "desc", "includeContent": "false"}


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
    filters = Filters.from_options(options)
    max_items = _max_items(options.get("max_items"))
    deadline = time.monotonic() + FETCH_BUDGET_S
    client = core.client_for(instance, timeout=REQUEST_TIMEOUT_S)
    try:
        plan = _SOURCE_REQUESTS[source](core, client, options)
        if "error_code" in plan:
            return plan
        try:
            bookmarks, _more = fetch_filtered(client, filters.push_into(plan), filters, max_items,
                                              deadline=deadline)
        except core.KarakeepError as err:
            # Karakeep without Meilisearch fails every search with a (masked) 500.
            if plan.get("paged") and err.status == 500:
                return _error("search_unavailable",
                              "Search isn't available on this Karakeep (is Meilisearch configured?).")
            raise
    except core.KarakeepError as err:
        return _error(err.kind, err.message)

    return {
        "source": source,
        "source_name": plan.get("name", ""),
        "title": str(options.get("title") or "").strip(),
        "instance": instance["name"],
        "items": [_row(b) for b in bookmarks],
    }


def _max_items(value: Any) -> int:
    """The Max items option, clamped to 1..MAX_ITEMS_CAP (the editor's min/max are hints only)."""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return DEFAULT_MAX_ITEMS
    return max(1, min(n, MAX_ITEMS_CAP))


# --------------------------------------------------------------------------- filters
# Types / Since / Include archived. Karakeep can apply some of them itself
# (``archived=false`` on GET /bookmarks, qualifiers in a search query), but List
# and Tag endpoints ignore ``archived``, search push-down can degrade silently
# (v0.32–0.34 mis-lex words starting with and/or) and Karakeep has no Image/PDF
# split, so every row is always re-checked here.

BOOKMARK_TYPES = ("link", "note", "image", "pdf")
SINCE = {"24h": (timedelta(hours=24), "age:<1d"),
         "7d": (timedelta(days=7), "age:<7d"),
         "30d": (timedelta(days=30), "age:<30d")}
_COARSE = {"link": "is:link", "note": "is:text", "image": "is:media", "pdf": "is:media"}


class Filters:
    """The cell's filters: ``types`` (None = every Bookmark Type), ``since`` (a
    key of ``SINCE`` or None = any age) and ``include_archived``."""

    def __init__(self, types: frozenset[str] | None = None, since: str | None = None,
                 include_archived: bool = False) -> None:
        self.types = types if types and set(types) != set(BOOKMARK_TYPES) else None
        self.since = since if since in SINCE else None
        self.include_archived = include_archived

    @classmethod
    def from_options(cls, options: dict) -> "Filters":
        raw = options.get("types")
        if isinstance(raw, str):  # hand-written/MCP cells may hold "pdf, note"
            raw = raw.split(",")
        types = frozenset(str(t).strip().lower() for t in raw or [] if str(t).strip().lower() in BOOKMARK_TYPES)
        archived = options.get("include_archived")
        if isinstance(archived, str):
            archived = archived.strip().lower() in ("1", "true", "yes", "on")
        return cls(types or None, str(options.get("since") or "any"), bool(archived))

    def keeps(self, bookmark: dict[str, Any], now: datetime) -> bool:
        if not self.include_archived and bookmark.get("archived") is True:
            return False
        if self.types is not None and _bookmark_type(bookmark) not in self.types:
            return False
        if self.since is not None:
            created = _parse_iso(bookmark.get("createdAt"))
            if created is None or created < now - SINCE[self.since][0]:
                return False
        return True

    def drops_rows_locally(self, plan: dict) -> bool:
        """Whether rows Karakeep returns for ``plan`` may still be dropped here
        (then pages are over-fetched at full size)."""
        if plan.get("paged"):  # search: qualifiers pushed, only the Image/PDF split is local
            return self.types is not None and len(self.types & {"image", "pdf"}) == 1
        archived_local = not self.include_archived and plan["path"] != "/bookmarks"
        return archived_local or self.types is not None or self.since is not None

    def push_into(self, plan: dict) -> dict:
        """``plan`` with the filters Karakeep can apply itself added to its request."""
        params = dict(plan.get("params", {}))
        if plan.get("paged"):
            params["q"] = self._search_query(plan)
        elif plan["path"] == "/bookmarks" and not self.include_archived:
            params["archived"] = "false"
        return {**plan, "params": params}

    def _search_query(self, plan: dict) -> str:
        query = plan["params"]["q"]
        user = plan.get("user_query", False)
        if user and not _balanced_parens(query):
            return query  # push-down would change its meaning: filter locally only
        quals = [] if self.include_archived else ["-is:archived"]
        if self.since is not None:
            quals.append(SINCE[self.since][1])
        if self.types is not None:
            coarse = sorted({_COARSE[t] for t in self.types}, key=list(_COARSE.values()).index)
            if len(coarse) < 3:
                quals.append(coarse[0] if len(coarse) == 1 else "(" + " or ".join(coarse) + ")")
        if not quals:
            return query
        # Qualifiers first: on v0.32–0.34 everything after a mis-lexed and/or word degrades to text.
        return " ".join(quals + [f"({query.strip()})" if user else query])


def _balanced_parens(query: str) -> bool:
    depth = 0
    for ch in "".join(query.split('"')[::2]):  # outside "quoted strings"
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth < 0:
            return False
    return depth == 0


def _parse_iso(value: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- paging
# Tesserae hydrates the whole page in 12 s: each request may take ≤4 s and one
# cell ≈8 s, so a new page is only requested while a full request still fits.
REQUEST_TIMEOUT_S = 4.0
FETCH_BUDGET_S = 8.0
MAX_PAGES = 5  # ≤500 Bookmarks scanned per fetch


def fetch_filtered(client, plan: dict, filters: Filters, limit: int, *,
                   max_pages: int = MAX_PAGES, deadline: float | None = None) -> tuple[list[dict[str, Any]], bool]:
    """Up to ``limit`` Bookmarks of ``plan`` that pass ``filters``, newest first.

    Follows the plan's cursor (List/Tag/All: opaque; search: numeric offset) and
    over-fetches pages while local filtering leaves fewer than ``limit`` rows,
    stopping at ``max_pages`` or when another ≤4 s request would pass
    ``deadline`` (``time.monotonic()``). Rows are de-duplicated by id (search
    offsets can shift between requests).

    Returns ``(rows, more)``: ``more`` is True when the Source may hold further
    matching Bookmarks beyond ``rows`` (limit reached with a page left, or a
    budget hit). Count mode calls this with ``limit=500``.
    """
    if deadline is None:
        deadline = time.monotonic() + FETCH_BUDGET_S
    now = datetime.now(timezone.utc)
    lossy = filters.drops_rows_locally(plan)
    per_page = PAGE_SIZE if lossy else min(PAGE_SIZE, limit)
    if not lossy and not plan.get("paged"):
        max_pages = -(-limit // per_page)  # every row Karakeep sends is kept
    params = {**plan.get("params", {}), **BASE_PARAMS, "limit": per_page}
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    cursor: Any = None
    for n in range(max(1, max_pages)):
        if n and time.monotonic() + REQUEST_TIMEOUT_S > deadline:
            break
        body = client.get_json(plan["path"], params)
        raw = body.get("bookmarks") if isinstance(body, dict) else None
        fresh = 0
        for b in raw if isinstance(raw, list) else []:
            if not isinstance(b, dict):
                continue
            key = str(b.get("id") or f"#{len(seen)}")
            if key in seen:
                continue
            seen.add(key)
            fresh += 1
            if filters.keeps(b, now):
                rows.append(b)
        cursor = body.get("nextCursor") if isinstance(body, dict) else None
        if not cursor or not fresh or len(rows) >= limit:
            break
        params = {**params, "cursor": str(cursor)}
    rows.sort(key=lambda b: str(b.get("createdAt") or ""), reverse=True)
    return rows[:limit], len(rows) > limit or bool(cursor)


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
    return _search_plan(query, query.strip(), user_query=True)


def _search_plan(query: str, name: str, *, user_query: bool = False) -> dict:
    """A search plan; ``user_query`` marks a user-typed query (wrapped in
    parentheses when filters are pushed in front of it, see ``Filters``)."""
    return {"path": "/bookmarks/search", "params": {"q": query}, "name": name, "paged": True,
            "user_query": user_query}


_SOURCE_REQUESTS = {
    "all": _plan_all,
    "favourites": _plan_favourites,
    "list": _plan_list,
    "tag": _plan_tag,
    "feed": _plan_feed,
    "search": _plan_search,
}


def _bookmark_type(bookmark: dict[str, Any]) -> str:
    """The Bookmark Type: link | note | image | pdf | unknown (Karakeep's asset
    ``assetType`` is what splits Image from PDF)."""
    content = bookmark.get("content") if isinstance(bookmark.get("content"), dict) else {}
    ctype = content.get("type")
    if ctype == "link":
        return "link"
    if ctype == "text":
        return "note"
    if ctype == "asset":
        return {"image": "image", "pdf": "pdf"}.get(str(content.get("assetType")), "unknown")
    return "unknown"


def _row(bookmark: dict[str, Any]) -> dict[str, str]:
    content = bookmark.get("content") if isinstance(bookmark.get("content"), dict) else {}
    btype = _bookmark_type(bookmark)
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
