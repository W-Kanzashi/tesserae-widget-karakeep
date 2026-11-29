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
     "items": [{"id", "title", "domain", "type", "created_at",
                "tags"?, "summary"?, "favicon"?, "thumbnail"?}]}
    ``type`` is the Bookmark Type: "link" | "note" | "image" | "pdf" | "unknown";
    ``domain`` is the link's host (empty for other types); ``created_at`` is ISO.
    Row extras (see ``_with_extras``) are present only when their toggle is on:
    ``tags`` (names, human first), ``summary`` (AI summary, "" if none),
    ``favicon`` / ``thumbnail`` (``data:`` URI, "" if unavailable); ``thumbnail``
    only for md/lg cells.
Payload (demo, before any Instance exists; no network calls):
    the list payload with ``"demo": true`` and ``"instance": ""``.
Payload (failure):
    {"error": "<English fallback>", "error_code": "<code>"}
    codes: core_missing, instance_missing, list_unset,
    list_missing, tag_unset, tag_missing, and the core client's
    error kinds (unreachable, unauthorized, forbidden, not_found, other).
"""
from __future__ import annotations

import base64
import hashlib
import io
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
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
    started = time.monotonic()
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
        body = client.get_json(plan["path"], {**plan.get("params", {}), **BASE_PARAMS})
    except core.KarakeepError as err:
        return _error(err.kind, err.message)

    raw = body.get("bookmarks") if isinstance(body, dict) else None
    bookmarks = [b for b in raw if isinstance(b, dict)] if isinstance(raw, list) else []
    bookmarks.sort(key=lambda b: str(b.get("createdAt") or ""), reverse=True)
    shown = bookmarks[:DEFAULT_MAX_ITEMS]
    return {
        "source": source,
        "source_name": plan.get("name", ""),
        "title": str(options.get("title") or "").strip(),
        "instance": instance["name"],
        "items": _with_extras([_row(b) for b in shown], shown, options, ctx, core, instance, started),
    }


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



# --------------------------------------------------------------------------- row extras
# Opt-in extras (cell toggles under "More options"), all off by default. Images
# are downscaled with Pillow and inlined as data: URIs (the panel may be offline
# and the payload is embedded in the page); without Pillow they are omitted and
# never fetched. Thumbnails: the stored banner asset (Karakeep, with the API
# Key) -> the page's remote preview image (any host, never with the API Key) ->
# none. Every fetch is bounded: <= MAX_TIMEOUT per request, the whole render
# within EXTRAS_DEADLINE of fetch() starting, IMAGE_MAX_BYTES per download.

EXTRAS_DEADLINE = 8.0  # s since fetch() started; Tesserae's page budget is 12 s
IMAGE_TIMEOUT = 4.0
IMAGE_MAX_BYTES = 5 * 1024 * 1024
IMAGE_WORKERS = 4
THUMB_BOX = (192, 128)
THUMB_QUALITY = 70
FAVICON_BOX = (32, 32)
CACHE_DIR = "images"
REMOTE_USER_AGENT = "Mozilla/5.0 (compatible; Tesserae karakeep_bookmarks)"


def _with_extras(rows: list[dict], bookmarks: list[dict], options: dict, ctx: dict,
                 core, instance: dict, started: float) -> list[dict]:
    want = {k: _on(options.get(f"show_{k}")) for k in ("tags", "summary", "favicon", "thumbnails")}
    want["thumbnails"] = want["thumbnails"] and _roomy(ctx)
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
        _run_image_jobs(jobs, ctx, core, instance, started + EXTRAS_DEADLINE)
    return rows


def _run_image_jobs(jobs: list, ctx: dict, core, instance: dict, deadline: float) -> None:
    cache = Path(str(ctx["data_dir"])) / CACHE_DIR if ctx.get("data_dir") else None

    def job(key: str, candidates: list) -> str:
        for kind, ref in candidates:
            uri = _image_data_uri(key, kind, ref, cache, core, instance, deadline)
            if uri:
                return uri
        return ""

    pool = ThreadPoolExecutor(max_workers=IMAGE_WORKERS)
    try:
        futures = {pool.submit(job, key, cands): (row, key) for row, key, cands in jobs}
        done, _ = wait(futures, timeout=max(0.0, deadline - time.monotonic()))
        for fut in done:
            row, key = futures[fut]
            try:
                row[key] = fut.result()
            except Exception:  # noqa: BLE001 - an extra never breaks the cell
                row[key] = ""
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _image_data_uri(key: str, kind: str, ref: str, cache: Path | None,
                    core, instance: dict, deadline: float) -> str:
    """One candidate image as a data: URI ("" when unavailable), cached on disk."""
    fmt = "png" if key == "favicon" else "jpeg"
    # Stored assets are keyed by Instance + asset id (immutable); remote images by URL.
    ident = f"{key}|{kind}|{instance['base_url'] if kind == 'asset' else ''}|{ref}"
    path = cache / f"{hashlib.sha1(ident.encode('utf-8')).hexdigest()}.{fmt}" if cache else None
    if path is not None and path.is_file():
        try:
            return _data_uri(fmt, path.read_bytes())
        except OSError:
            pass
    timeout = min(IMAGE_TIMEOUT, deadline - time.monotonic())
    if timeout <= 0.1:
        return ""
    raw = _download_asset(core, instance, ref, timeout) if kind == "asset" else _download_remote(ref, timeout)
    small = _shrink(raw, key) if raw else None
    if not small:
        return ""
    if path is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(small)
        except OSError:
            pass
    return _data_uri(fmt, small)


def _download_asset(core, instance: dict, asset_id: str, timeout: float) -> bytes | None:
    """A stored asset from the Instance itself: the only image request that carries the API Key."""
    quoted = urllib.parse.quote(asset_id, safe="")
    try:
        return core.client_for(instance, timeout=timeout).get_bytes(f"/assets/{quoted}", IMAGE_MAX_BYTES)
    except core.KarakeepError:  # 403 without assets:read, 404, too large, unreachable
        return None


class _HttpOnlyRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, newurl) if _http_url(newurl) else None


_REMOTE_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HttpOnlyRedirects())


def _download_remote(url: str, timeout: float) -> bytes | None:
    """A third-party image (og:image, favicon): no credentials, http(s) only, size-capped."""
    req = urllib.request.Request(url, headers={"Accept": "image/*", "User-Agent": REMOTE_USER_AGENT})
    try:
        with _REMOTE_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read(IMAGE_MAX_BYTES + 1)
    except Exception:  # noqa: BLE001 - HTTP errors, timeouts, TLS, bad URLs: just no image
        return None
    return raw if len(raw) <= IMAGE_MAX_BYTES else None


def _shrink(raw: bytes, key: str) -> bytes | None:
    """Downscale + re-encode (thumbnail: JPEG; favicon: PNG); None when undecodable."""
    image_mod = _pillow()
    if image_mod is None:
        return None
    try:
        with image_mod.open(io.BytesIO(raw)) as im:
            box = FAVICON_BOX if key == "favicon" else THUMB_BOX
            im.draft("RGB", box)  # cheap JPEG pre-scale; no-op for other formats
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
    """md/lg cell: the longer side exceeds 400 px (the client's sm limit); 0/unknown counts as md."""
    try:
        longer = max(int(ctx.get("cell_w") or 0), int(ctx.get("cell_h") or 0))
    except (TypeError, ValueError):
        longer = 0
    return longer == 0 or longer > 400


def _on(value: Any) -> bool:
    return value is True or str(value).strip().lower() in ("true", "1", "on", "yes")


def _http_url(value: Any) -> bool:
    return isinstance(value, str) and urllib.parse.urlsplit(value).scheme in ("http", "https")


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
