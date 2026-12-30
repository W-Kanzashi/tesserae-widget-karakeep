"""karakeep_bookmarks: newest Bookmarks from one Karakeep Instance.

``fetch()`` resolves the cell's Instance through ``karakeep_core`` (via the live
plugin registry; this plugin never stores credentials), maps the cell's Source
(All, Favourites, a List, a Tag, a Feed or "All feeds", a Search Query; see
``_SOURCE_REQUESTS``) to a Karakeep request for the newest Bookmarks, applies the cell's filters (Types,
Since, Include archived; see ``Filters``) up to Max items (``fetch_filtered``)
and returns a render payload for ``client.js``. It never raises. The payload carries codes and raw values only (the server has no
locale); ``client.js`` translates and formats them.

Payload (list):
    {"display": "list",
     "source": "all" | "favourites" | "list" | "tag" | "feed" | "search",
     "source_name": "<List/tag/Feed name, the Search Query; empty for All,
                     Favourites and All feeds>",
     "title": "<Title option, stripped; empty = header from the Source>",
     "instance": "<Instance name>",
     "excerpt_lines"?: 1 | 2 | 3,
     "items": [{"id", "title", "domain", "type", "created_at",
                "tags"?, "summary"?, "excerpt"?, "favicon"?, "thumbnail"?}]}
    ``type`` is the Bookmark Type: "link" | "note" | "image" | "pdf" | "unknown";
    ``domain`` is the link's host (empty for other types); ``created_at`` is ISO.
    Row extras (see ``_with_extras``) are present only when their toggle is on:
    ``tags`` (names, human first), ``summary`` (AI summary, "" if none),
    ``excerpt`` (the Bookmark's own first 1–3 lines, "" if none; also sets
    ``excerpt_lines`` at the top level), ``favicon`` / ``thumbnail`` (``data:``
    URI, "" if unavailable); ``thumbnail`` only for md/lg cells. ``excerpt``
    needs Karakeep's ``includeContent=true`` on the listing request; it prefers
    extracted page text, then the description / note / asset text.
Payload (count; Display "count", and always in xs cells, see ``_display``):
    the list payload's header keys with ``"display": "count"`` and, instead of
    ``items``, ``"count": <matches found>, "capped": <bool>``. Karakeep has no
    per-Source totals, so Count pages through the Source with the same filters
    (``fetch_filtered``, 100 per page) up to ``COUNT_CAP``; ``capped`` means paging
    stopped early (the cap, 500 Bookmarks scanned, or the fetch budget), so the
    count is a lower bound ("500+", "230+").
Payload (stale; a Karakeep error after an earlier success, see ``_cached``):
    the last good list payload plus
    ``"stale": {"age_s": <seconds since that fetch>, "error_code": "<why>"}``.
Payload (demo, before any Instance exists; no network calls):
    the list payload with ``"demo": true`` and ``"instance": ""``.
Payload (failure):
    {"error": "<English fallback>", "error_code": "<code>"}
    codes: core_missing, instance_missing, list_unset,
    list_missing, tag_unset, tag_missing, feed_unset, feed_missing,
    feed_unsearchable, query_unset, search_unavailable, and the core client's
    error kinds (unreachable, unauthorized, forbidden, not_found, other).
    Only the core client's kinds fall back to a stale payload; configuration
    errors always show their card.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import secrets
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, wait
from html.parser import HTMLParser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flask import current_app

CORE_ID = "karakeep_core"
DEFAULT_MAX_ITEMS = 20
MAX_ITEMS_CAP = 100
COUNT_CAP = 500  # Count pages through at most this many matches, then shows "500+"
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
    try:
        return _fetch(options, ctx, time.monotonic())
    except Exception:  # noqa: BLE001 - last resort: fetch() never raises (a broken core, junk options)
        return _error("other", "Something went wrong loading this cell.")


def _fetch(options: dict, ctx: dict, started: float) -> dict:
    core = _core()
    if core is None:
        return _error("core_missing", "Karakeep Core is not installed or is disabled.")
    instances = core.list_instances()
    if not instances:
        return _demo_payload(_display(options, ctx))
    wanted = str(options.get("instance") or "")
    # Empty/missing id = first Instance; an unknown id is an error, never a fallback.
    instance = core.get_instance(wanted or instances[0]["id"])
    if instance is None:
        return _error("instance_missing", "This Karakeep Instance no longer exists.")
    return _cached(ctx, options, instance["id"], lambda: _fetch_bookmarks(core, instance, options, ctx, started))


def _fetch_bookmarks(core, instance: dict, options: dict, ctx: dict, started: float) -> dict:
    """One live fetch for a resolved Instance: a list payload or an error payload."""
    source = str(options.get("source") or "all")
    if source not in _SOURCE_REQUESTS:
        source = "all"
    filters = Filters.from_options(options)
    display = _display(options, ctx)
    limit = COUNT_CAP if display == "count" else _max_items(options.get("max_items"))
    lines = _content_lines(options) if display == "list" else 0
    deadline = started + FETCH_BUDGET_S
    client = core.client_for(instance, timeout=REQUEST_TIMEOUT_S)
    try:
        plan = _SOURCE_REQUESTS[source](core, client, options)
        if "error_code" in plan:
            return plan
        try:
            bookmarks, more = fetch_filtered(client, filters.push_into(plan), filters, limit,
                                             deadline=deadline, include_content=lines > 0)
        except core.KarakeepError as err:
            # Karakeep without Meilisearch fails every search with a (masked) 500.
            if plan.get("paged") and err.status == 500:
                return _error("search_unavailable",
                              "Search isn't available on this Karakeep (is Meilisearch configured?).")
            raise
    except core.KarakeepError as err:
        return _error(err.kind, err.message)

    payload = {
        "display": display,
        "source": source,
        "source_name": plan.get("name", ""),
        "title": str(options.get("title") or "").strip(),
        "instance": instance["name"],
    }
    if display == "count":
        # ``more``: the cap or the fetch budget stopped paging, so this is a lower bound.
        return {**payload, "count": len(bookmarks), "capped": more}
    if lines:
        payload["excerpt_lines"] = lines
    return {**payload,
            "items": _with_extras([_row(b) for b in bookmarks], bookmarks, options, ctx, core, instance, started,
                                  lines=lines)}


def _display(options: dict, ctx: dict) -> str:
    """The Display option ("list" | "count"); extra-small cells always count."""
    if _size_name(ctx) == "xs":
        return "count"
    return "count" if str(options.get("display") or "").strip().lower() == "count" else "list"


def _content_lines(options: dict) -> int:
    """The Show first lines option: 0 (off) or 1..3 lines of the Bookmark's own text."""
    value = str(options.get("show_content") or "").strip().lower()
    if value.isdigit():
        n = int(value)
        if 1 <= n <= EXCERPT_LINES_MAX:
            return n
    return 0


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
        elif not isinstance(raw, (list, tuple, set, frozenset)):
            raw = []  # junk (a number, true, an object): every Bookmark Type
        types = frozenset(str(t).strip().lower() for t in raw or [] if str(t).strip().lower() in BOOKMARK_TYPES)
        return cls(types or None, str(options.get("since") or "any"), _on(options.get("include_archived")))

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
        if plan.get("paged") and self._can_push(plan):  # qualifiers pushed: only the Image/PDF split is local
            return self.types is not None and len(self.types & {"image", "pdf"}) == 1
        # GET /bookmarks applies ``archived`` itself; Lists, Tags and unpushable searches don't.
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

    @staticmethod
    def _can_push(plan: dict) -> bool:
        """Whether qualifiers can go in front of a search plan's query (not a
        user-typed query with unbalanced parentheses)."""
        return not plan.get("user_query") or _balanced_parens(plan["params"]["q"])

    def _search_query(self, plan: dict) -> str:
        query = plan["params"]["q"]
        user = plan.get("user_query", False)
        if not self._can_push(plan):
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
                   max_pages: int = MAX_PAGES, deadline: float | None = None,
                   include_content: bool = False) -> tuple[list[dict[str, Any]], bool]:
    """Up to ``limit`` Bookmarks of ``plan`` that pass ``filters``, newest first.

    Follows the plan's cursor (List/Tag/All: opaque; search: numeric offset) and
    over-fetches pages while local filtering leaves fewer than ``limit`` rows,
    stopping at ``max_pages`` or when another ≤4 s request would pass
    ``deadline`` (``time.monotonic()``). Rows are de-duplicated by id (search
    offsets can shift between requests). ``include_content`` asks Karakeep for
    each Bookmark's full text (``htmlContent`` etc.) instead of metadata only.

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
    params = {**plan.get("params", {}), **BASE_PARAMS,
              "includeContent": "true" if include_content else "false", "limit": per_page}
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
    if path is not None:
        _write_atomic(path, json.dumps(data).encode("utf-8"))


def _write_atomic(path: Path, data: bytes) -> None:
    """Write via a unique temp file (0600) + ``os.replace``: concurrent renders and image
    workers never read half a file. Errors are swallowed: a read-only data dir only
    costs resilience, never the render."""
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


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


def _safe_id(value: str) -> bool:
    """True when ``value`` is a safe single URL path segment (never ``.``, ``..``, or slashes)."""
    return bool(value) and value not in (".", "..") and "/" not in value and "\\" not in value


def _plan_collection(core, client, kind: str, wanted: Any) -> dict:
    """A List or Tag Source: look up its name (header), then list its Bookmarks.

    The lookup doubles as the existence check: an unknown List 404s everywhere,
    but an unknown Tag's bookmarks come back 200 + empty, so only ``/tags/{id}`` tells.
    """
    noun = kind.capitalize()
    raw_id = str(wanted or "")
    if not raw_id:
        return _error(f"{kind}_unset", f"Choose a {noun} in this cell's options.")
    if not _safe_id(raw_id):
        return _error(f"{kind}_missing", f"This {noun} no longer exists. Pick another one in this cell's options.")
    quoted = urllib.parse.quote(raw_id, safe="")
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


# --------------------------------------------------------------------------- first lines
# The Show first lines option displays the Bookmark's own text, never its AI
# summary. Karakeep's link ``htmlContent`` (only sent with includeContent=true)
# is rendered HTML, so strip it to plain text; Notes and assets already carry
# text. The first 3 non-empty lines (up to EXCERPT_MAX_CHARS) are enough for a
# 1–3 line cell, and keep the cached payload small.

EXCERPT_LINES_MAX = 3
EXCERPT_MAX_CHARS = 600
_HTML_SKIP = frozenset({"head", "title", "script", "style", "noscript", "template", "svg"})
_HTML_HEAD_TAGS = frozenset({
    "base", "title", "meta", "link", "style", "script", "noscript", "template",
})
_HTML_BREAK = frozenset({
    "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt", "figcaption",
    "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main",
    "nav", "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul", "br",
})


class _HTMLText(HTMLParser):
    """Collect visible text from HTML, turning block boundaries into newlines."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip: list[str] = []  # open skipped tags, innermost last

    def _close_unclosed_head(self, tag: str) -> None:
        # HTML allows <head> to end implicitly when body content starts.
        if self._skip == ["head"] and tag not in _HTML_HEAD_TAGS:
            self._skip.clear()

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in _HTML_SKIP:
            self._skip.append(tag)
            return
        self._close_unclosed_head(tag)
        if not self._skip and tag in _HTML_BREAK:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in _HTML_SKIP:
            return  # a self-closing skipped tag has no content
        self._close_unclosed_head(tag)
        if not self._skip and tag in _HTML_BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._skip:
            if tag in self._skip:
                while self._skip:
                    if self._skip.pop() == tag:
                        break
            return
        if tag in _HTML_BREAK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _html_text(raw: str) -> str:
    parser = _HTMLText()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:  # noqa: BLE001 - malformed HTML still has usable text before the error
        pass
    return "".join(parser.parts)


def _excerpt_lines(value: Any, max_lines: int) -> str:
    """The first ``max_lines`` non-empty lines, whitespace-collapsed and bounded."""
    if not isinstance(value, str):
        return ""
    lines: list[str] = []
    for raw in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = " ".join(raw.split())
        if line:
            lines.append(line)
            if len(lines) >= max_lines:
                break
    return "\n".join(lines)[:EXCERPT_MAX_CHARS].rstrip()


def _excerpt(bookmark: dict[str, Any], content: dict[str, Any], max_lines: int) -> str:
    """The first lines of the Bookmark itself: note/asset text, page text or description."""
    btype = content.get("type")
    candidates: list[Any] = []
    if btype == "text":
        candidates.append(content.get("text"))
    elif btype == "link":
        html = content.get("htmlContent")
        if isinstance(html, str) and html.strip():
            candidates.append(_html_text(html))
        candidates.append(content.get("description"))
    elif btype == "asset":
        candidates.append(content.get("content"))
    candidates.append(bookmark.get("note"))  # a user note, when the content is empty
    for candidate in candidates:
        excerpt = _excerpt_lines(candidate, max_lines)
        if excerpt:
            return excerpt
    return ""


# --------------------------------------------------------------------------- row extras
# Opt-in extras (cell toggles under "More options"), all off by default. Images
# are downscaled with Pillow and inlined as data: URIs (the panel may be offline
# and the payload is embedded in the page); without Pillow they are omitted and
# never fetched. Thumbnails: the stored banner asset (Karakeep, with the API
# Key) -> the page's remote preview image (any public host, never with the API
# Key) -> none. Remote image URLs come from the bookmarked page, so they only go
# through Tesserae's SSRF guard (see ``_download_remote``). Every fetch is
# bounded: <= IMAGE_TIMEOUT per request, the whole render within EXTRAS_DEADLINE
# of fetch() starting, IMAGE_MAX_BYTES per download, IMAGE_MAX_PIXELS per decode.

EXTRAS_DEADLINE = 8.0  # s since fetch() started; Tesserae's page budget is 12 s
IMAGE_TIMEOUT = 4.0
IMAGE_MAX_BYTES = 1 * 1024 * 1024
IMAGE_MAX_PIXELS = 16_000_000  # ~4000x4000; bounds decoded memory before convert()
ALLOWED_IMAGE_FORMATS = ("JPEG", "PNG", "GIF", "WEBP", "ICO", "BMP")
IMAGE_WORKERS = 4
IMAGE_CACHE_MAX_FILES = 500
THUMB_BOX = (192, 128)
THUMB_QUALITY = 70
FAVICON_BOX = (32, 32)
CACHE_DIR = "images"
REMOTE_USER_AGENT = "Mozilla/5.0 (compatible; Tesserae karakeep_bookmarks)"
_IMAGE_POOL = ThreadPoolExecutor(max_workers=IMAGE_WORKERS)


def _with_extras(rows: list[dict], bookmarks: list[dict], options: dict, ctx: dict,
                 core, instance: dict, started: float, *, lines: int = 0) -> list[dict]:
    want = {k: _on(options.get(f"show_{k}")) for k in ("tags", "summary", "favicon", "thumbnails")}
    want["thumbnails"] = want["thumbnails"] and _roomy(ctx)
    want["excerpt"] = lines > 0
    if not any(want.values()):
        return rows
    pillow = _pillow()
    jobs: list[tuple[dict, str, list]] = []  # (row, key, candidates)
    for row, bm in zip(rows, bookmarks):
        content = bm.get("content") if isinstance(bm.get("content"), dict) else {}
        if want["tags"]:
            tags = bm.get("tags") if isinstance(bm.get("tags"), list) else []
            row["tags"] = [str(t["name"]) for t in tags if isinstance(t, dict) and t.get("name")]
        if want["summary"]:
            summary = bm.get("summary")
            row["summary"] = summary.strip() if isinstance(summary, str) else ""
        if want["excerpt"]:
            row["excerpt"] = _excerpt(bm, content, lines)
        if want["favicon"]:
            row["favicon"] = ""
            if pillow and _http_url(content.get("favicon")):
                jobs.append((row, "favicon", [("remote", content["favicon"])]))
        if want["thumbnails"]:
            row["thumbnail"] = ""
            candidates = []
            if content.get("type") == "link":
                if content.get("imageAssetId"):
                    candidates.append(("asset", str(content["imageAssetId"])))
                if _http_url(content.get("imageUrl")):
                    candidates.append(("remote", content["imageUrl"]))
            if pillow and candidates:
                jobs.append((row, "thumbnail", candidates))
    if jobs:
        cache = Path(str(ctx["data_dir"])) / CACHE_DIR if ctx.get("data_dir") else None
        _run_image_jobs(jobs, _ImageFetch(core, instance, started + EXTRAS_DEADLINE, cache))
    return rows


class _ImageFetch:
    """What every image download of one render shares: the core and Instance (for
    stored assets), the render's deadline (``time.monotonic()``) and the on-disk cache
    dir (None = no caching)."""

    def __init__(self, core, instance: dict, deadline: float, cache: Path | None) -> None:
        self.core = core
        self.instance = instance
        self.deadline = deadline
        self.cache = cache


def _run_image_jobs(jobs: list, fetch: _ImageFetch) -> None:
    def job(key: str, candidates: list) -> str:
        for kind, ref in candidates:
            uri = _image_data_uri(fetch, key, kind, ref)
            if uri:
                return uri
        return ""

    futures = {_IMAGE_POOL.submit(job, key, cands): (row, key) for row, key, cands in jobs}
    done, pending = wait(futures, timeout=max(0.0, fetch.deadline - time.monotonic()))
    for fut in pending:
        fut.cancel()
    for fut in done:
        row, key = futures[fut]
        try:
            row[key] = fut.result()
        except Exception:  # noqa: BLE001 - an extra never breaks the cell
            row[key] = ""


def _prune_image_cache(cache: Path) -> None:
    """Keep the on-disk image cache bounded so long-running RSS feeds never fill disk."""
    try:
        files = [p for p in cache.iterdir() if p.is_file() and not p.name.startswith(".")]
        if len(files) <= IMAGE_CACHE_MAX_FILES:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        for old in files[: len(files) - (IMAGE_CACHE_MAX_FILES * 4 // 5)]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def _image_data_uri(fetch: _ImageFetch, key: str, kind: str, ref: str) -> str:
    """One candidate image as a data: URI ("" when unavailable), cached on disk."""
    fmt = "png" if key == "favicon" else "jpeg"
    # Stored assets are keyed by Instance + asset id (immutable); remote images by URL.
    ident = f"{key}|{kind}|{fetch.instance['base_url'] if kind == 'asset' else ''}|{ref}"
    cache = fetch.cache
    path = cache / f"{hashlib.sha1(ident.encode('utf-8')).hexdigest()}.{fmt}" if cache else None
    if path is not None and path.is_file():
        try:
            return _data_uri(fmt, path.read_bytes())
        except OSError:
            pass
    timeout = min(IMAGE_TIMEOUT, fetch.deadline - time.monotonic())
    if timeout <= 0.1:
        return ""
    raw = _download_asset(fetch, ref, timeout) if kind == "asset" else _download_remote(ref, timeout)
    small = _shrink(raw, key) if raw else None
    if not small:
        return ""
    if path is not None:
        _write_atomic(path, small)  # image workers may write the same file concurrently
        _prune_image_cache(cache)
    return _data_uri(fmt, small)


def _download_asset(fetch: _ImageFetch, asset_id: str, timeout: float) -> bytes | None:
    """A stored asset from the Instance itself: the only image request that carries the API Key
    (and only to the Instance's own origin: the core client drops it on a cross-origin redirect)."""
    if not _safe_id(asset_id):
        return None
    core = fetch.core
    quoted = urllib.parse.quote(asset_id, safe="")
    try:
        return core.client_for(fetch.instance, timeout=timeout).get_bytes(f"/assets/{quoted}", IMAGE_MAX_BYTES)
    except core.KarakeepError:  # 403 without assets:read, 404, too large, unreachable
        return None


def _net_guard():
    """Tesserae's SSRF guard (``app.net_guard``), or None on a host too old to have
    its ``fetch_bytes`` (remote images are then omitted, never fetched unguarded)."""
    try:
        from app import net_guard
    except ImportError:
        return None
    return net_guard if callable(getattr(net_guard, "fetch_bytes", None)) else None


def _download_remote(url: str, timeout: float) -> bytes | None:
    """A third-party image (og:image, favicon): no credentials, SSRF-guarded, size-capped.

    The URL is whatever the bookmarked page declared, so it is fetched only through
    ``app.net_guard``: loopback, private and link-local (cloud metadata) addresses
    are refused, on the first request and on every redirect hop.
    """
    guard = _net_guard()
    if guard is None:
        return None
    try:
        raw, _ = guard.fetch_bytes(
            url,
            headers={"Accept": "image/*", "User-Agent": REMOTE_USER_AGENT},
            timeout=timeout,
            max_bytes=IMAGE_MAX_BYTES,
        )
    except Exception:  # noqa: BLE001 - blocked URL, too large, HTTP errors, timeouts, TLS: just no image
        return None
    return raw


def _shrink(raw: bytes, key: str) -> bytes | None:
    """Downscale + re-encode (thumbnail: JPEG; favicon: PNG); None when undecodable."""
    image_mod = _pillow()
    if image_mod is None:
        return None
    try:
        with image_mod.open(io.BytesIO(raw), formats=ALLOWED_IMAGE_FORMATS) as im:
            box = FAVICON_BOX if key == "favicon" else THUMB_BOX
            im.draft("RGB", box)  # cheap JPEG pre-scale; no-op for other formats
            w, h = im.size
            if w <= 0 or h <= 0 or w * h > IMAGE_MAX_PIXELS:
                return None
            im = im.convert("RGBA" if key == "favicon" else "RGB")
            im.thumbnail(box)
            buf = io.BytesIO()
            if key == "favicon":
                im.save(buf, format="PNG", optimize=True)
            else:
                im.save(buf, format="JPEG", quality=THUMB_QUALITY, optimize=True)
            return buf.getvalue()
    except Exception:  # noqa: BLE001 - corrupt, unsupported, decompression bomb
        return None


def _pillow():
    """PIL.Image, or None when Pillow is unavailable (extras then quietly omit images)."""
    try:
        from PIL import Image
    except ImportError:
        return None
    return Image


def _data_uri(fmt: str, raw: bytes) -> str:
    return f"data:image/{fmt};base64," + base64.b64encode(raw).decode("ascii")


def _roomy(ctx: dict) -> bool:
    """md/lg cell (see ``_size_name``; 0/unknown counts as md)."""
    return _size_name(ctx) in ("md", "lg")


def _on(value: Any) -> bool:
    return value is True or str(value).strip().lower() in ("true", "1", "on", "yes")


def _http_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return urllib.parse.urlsplit(value).scheme in ("http", "https")
    except ValueError:
        return False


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


def _demo_payload(display: str = "list") -> dict[str, Any]:
    if display == "count":
        return {"display": "count", "source": "all", "instance": "", "demo": True,
                "count": len(_DEMO_BOOKMARKS), "capped": False}
    now = datetime.now(timezone.utc).replace(microsecond=0)
    return {
        "display": "list",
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
