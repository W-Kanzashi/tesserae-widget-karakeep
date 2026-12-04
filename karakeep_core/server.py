"""karakeep_core: the shared Karakeep Instances of the Karakeep Widget Family.

A Tesserae ``data`` plugin (no widget). It owns the list of Karakeep Instances
(ADR 0001), persisted as ``instances.json`` in this plugin's data dir, and an
admin page at ``/plugins/karakeep_core/`` to add, edit, rename, remove and test them
(base URLs are normalised on save; API Keys are write-only).

Public interface (widgets reach it per call through the live plugin registry,
``current_app.config["PLUGIN_REGISTRY"].get("karakeep_core").server_module``;
never import this module or cache it). Keep these signatures stable — future
widgets (``karakeep_feeds``, ``karakeep_stats``) reuse them:

- ``list_instances()`` -> ``[{"id", "name", "base_url"}]`` in admin-page order.
  Never includes the API Key.
- ``get_instance(instance_id)`` -> ``{"id", "name", "base_url", "api_key"}`` or
  ``None``. Server-side use only: never put the result in a render payload.
- ``choices(name, options=None)`` -> dropdown rows ``{"value", "label"}`` for a
  widget's ``choices_from`` key (widgets export their own ``choices`` and
  delegate here). ``"instances"`` lists Instances; ``"lists"``/``"tags"``/``"feeds"``
  list the Lists ("Parent / Child" labels) / Tags / Feeds (after a synthetic
  ``ALL_FEEDS`` "All feeds" row) of the cell's Instance
  (``options["instance"]``, or the first Instance when empty), sorted by label.
  Problems (no Instances, Instance removed, Karakeep error, nothing to list)
  give one ``note: True`` hint row; unknown names give ``[]``. ``options`` is
  the cell's saved options (Tesserae ≥ 0.514) and may be empty.
- ``client_for(instance, timeout=4.0)`` -> ``KarakeepClient`` for an Instance
  returned by ``get_instance``.
- ``KarakeepClient(base_url, api_key, timeout=4.0)``: thin read-only client for
  Karakeep's REST API. ``.get_json(path, params=None)`` does
  ``GET {base}/api/v1{path}?{params}`` with ``Authorization: Bearer <key>`` and a
  Tesserae User-Agent and returns the parsed JSON. The base URL may be given with
  or without a trailing slash or ``/api/v1``. ``timeout`` is per request and capped
  at ``MAX_TIMEOUT`` (4 s) so a page of cells stays inside Tesserae's 12 s
  hydration budget. Environment proxies are ignored (no env reads). Redirects
  are followed to http(s) only, and the API Key is dropped as soon as one leaves
  the Instance's origin (scheme, host, port; http:80 -> https:443 on the same
  host keeps it).
  ``.get_bytes(path, max_bytes)`` does the same GET for a binary resource (e.g.
  ``/assets/{id}``, needs ``assets:read``) and returns the raw body; a body larger
  than ``max_bytes`` raises ``KarakeepError("other", ...)``.
- ``KarakeepError(kind, message, status=None)``: the only exception the client
  raises. ``kind`` is one of ``ERROR_KINDS``:
  ``unreachable`` (DNS, refused, TLS, timeout), ``unauthorized`` (401: key
  rejected), ``forbidden`` (403: key lacks a scope; ``message`` names it),
  ``not_found`` (404: resource gone or wrong URL), ``other`` (any other status,
  or a non-JSON body).

Functions taking ``data_dir=None`` read the core's data dir from the registry
inside an app context; pass ``data_dir`` explicitly to use them without one.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from werkzeug.wrappers import Response

PLUGIN_ID = "karakeep_core"
_INSTANCES_FILE = "instances.json"
MAX_TIMEOUT = 4.0
MAX_JSON_BYTES = 4 * 1024 * 1024
_READ_CHUNK = 64 * 1024
USER_AGENT = "tesserae/0.1 (+karakeep_core)"
ERROR_KINDS = ("unreachable", "unauthorized", "forbidden", "not_found", "other")
_STORAGE_LOCK = threading.Lock()


# --------------------------------------------------------------------------- storage

def _data_dir(data_dir: str | Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    plugin = current_app.config["PLUGIN_REGISTRY"].get(PLUGIN_ID)  # per call, never cached
    if plugin is None:
        raise RuntimeError("karakeep_core plugin not registered")
    return Path(plugin.data_dir)


def _load(data_dir: str | Path | None = None) -> list[dict[str, Any]]:
    try:
        data = json.loads((_data_dir(data_dir) / _INSTANCES_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("instances") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    return [i for i in items if isinstance(i, dict) and isinstance(i.get("id"), str) and i["id"]]


def _save(items: list[dict[str, Any]], data_dir: str | Path | None = None) -> None:
    path = _data_dir(data_dir) / _INSTANCES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    # Holds API Keys in plain text (ADR 0001): created 0600, never readable by others.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"instances": items}, indent=2))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)  # atomic
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# --------------------------------------------------------------------------- public interface

def list_instances(data_dir: str | Path | None = None) -> list[dict[str, str]]:
    """All Instances as ``{"id", "name", "base_url"}`` (no API Key), in admin-page order."""
    return [
        {"id": i["id"], "name": str(i.get("name") or i["id"]), "base_url": str(i.get("base_url") or "")}
        for i in _load(data_dir)
    ]


def get_instance(instance_id: str, data_dir: str | Path | None = None) -> dict[str, str] | None:
    """The Instance with this id, including its API Key, or ``None``. Server-side only."""
    for i in _load(data_dir):
        if i["id"] == instance_id:
            return {"id": i["id"], "name": str(i.get("name") or i["id"]),
                    "base_url": str(i.get("base_url") or ""), "api_key": str(i.get("api_key") or "")}
    return None


def choices(name: str, options: dict | None = None) -> list[dict[str, Any]]:
    """Dropdown rows for widgets' ``choices_from`` keys. See module docstring."""
    if name == "instances":
        rows: list[dict[str, Any]] = [{"value": i["id"], "label": i["name"]} for i in list_instances()]
        return rows or [_note("Add a Karakeep Instance under Plugins → Karakeep Core.")]
    if name in _REMOTE_CHOICES:
        return _remote_choices(name, options or {})
    return []


CHOICES_TIMEOUT = 3.0  # the editor waits on this; keep it snappy


def _note(label: str) -> dict[str, Any]:
    return {"value": "", "label": label, "note": True}


def _list_rows(body: Any) -> list[dict[str, str]]:
    """``GET /lists`` -> rows labelled "Parent / Child" for nested Lists, sorted by label."""
    items = body.get("lists") if isinstance(body, dict) else None
    lists = {str(i["id"]): i for i in items or [] if isinstance(i, dict) and i.get("id")}

    def label(item: dict, depth: int = 0) -> str:
        name = str(item.get("name") or item["id"])
        parent = lists.get(str(item.get("parentId") or ""))
        return f"{label(parent, depth + 1)} / {name}" if parent and depth < 10 else name

    rows = [{"value": lid, "label": label(item)} for lid, item in lists.items()]
    return sorted(rows, key=lambda r: r["label"].casefold())


def _tag_rows(body: Any) -> list[dict[str, str]]:
    """``GET /tags`` (no query: older servers lack sort/limit) -> rows sorted by name."""
    items = body.get("tags") if isinstance(body, dict) else None
    rows = [{"value": str(i["id"]), "label": str(i.get("name") or i["id"])}
            for i in items or [] if isinstance(i, dict) and i.get("id")]
    return sorted(rows, key=lambda r: r["label"].casefold())


ALL_FEEDS = "__all__"  # synthetic Feed choice: every Feed Bookmark (search ``source:rss``)


def _feed_rows(body: Any) -> list[dict[str, str]]:
    """``GET /feeds`` -> "All feeds" first, then the Feeds sorted by name."""
    items = body.get("feeds") if isinstance(body, dict) else None
    rows = [{"value": str(i["id"]), "label": str(i.get("name") or i["id"])}
            for i in items or [] if isinstance(i, dict) and i.get("id")]
    return [{"value": ALL_FEEDS, "label": "All feeds"}, *sorted(rows, key=lambda r: r["label"].casefold())]


# choices_from key -> (Karakeep path, response -> rows).
_REMOTE_CHOICES = {
    "lists": ("/lists", _list_rows),
    "tags": ("/tags", _tag_rows),
    "feeds": ("/feeds", _feed_rows),
}


def _remote_choices(name: str, options: dict) -> list[dict[str, Any]]:
    """Rows fetched from the cell's Instance: ``options["instance"]``, or the first
    Instance when it is empty/missing (hosts < 0.514 pass no options)."""
    instances = list_instances()
    if not instances:
        return [_note("Add a Karakeep Instance under Plugins → Karakeep Core.")]
    wanted = str(options.get("instance") or "") or instances[0]["id"]
    instance = get_instance(wanted)
    if instance is None:
        return [_note("This Karakeep Instance no longer exists. Pick another one and save.")]
    path, to_rows = _REMOTE_CHOICES[name]
    try:
        rows = to_rows(client_for(instance, timeout=CHOICES_TIMEOUT).get_json(path))
    except KarakeepError as err:
        return [_note(f"Couldn't load {name} from {instance['name']}: {err.message}")]
    return rows or [_note(f"No {name} on {instance['name']} yet.")]


# --------------------------------------------------------------------------- HTTP client

class KarakeepError(Exception):
    """A classified failure talking to a Karakeep Instance (see ``ERROR_KINDS``)."""

    def __init__(self, kind: str, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind if kind in ERROR_KINDS else "other"
        self.message = message
        self.status = status


def normalise_base_url(base_url: str) -> str:
    """``http://h:3000/``, ``http://h:3000/api/v1`` … -> ``http://h:3000`` (no trailing slash)."""
    url = (base_url or "").strip().rstrip("/")
    for suffix in ("/api/v1", "/api"):
        if url.lower().endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
            break
    return url


class KarakeepClient:
    """Read-only client for one Karakeep Instance's ``/api/v1``. See module docstring."""

    def __init__(self, base_url: str, api_key: str, timeout: float = MAX_TIMEOUT) -> None:
        self.base_url = normalise_base_url(base_url)
        self.api_key = api_key
        self.timeout = max(0.1, min(float(timeout), MAX_TIMEOUT))
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SameOriginAuthRedirects())

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        raw = self._get(path, params, "application/json", MAX_JSON_BYTES)
        if len(raw) > MAX_JSON_BYTES:
            raise KarakeepError("other", f"Response larger than {MAX_JSON_BYTES} bytes", status=200)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise KarakeepError("other", "Not a Karakeep API response (is the base URL right?)",
                                status=200) from None

    def get_bytes(self, path: str, max_bytes: int) -> bytes:
        raw = self._get(path, None, "*/*", max_bytes)
        if len(raw) > max_bytes:
            raise KarakeepError("other", f"Response larger than {max_bytes} bytes", status=200)
        return raw

    def _get(self, path: str, params: dict[str, Any] | None, accept: str, max_bytes: int) -> bytes:
        url = f"{self.base_url}/api/v1/{path.lstrip('/')}"
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.api_key}",
            "Accept": accept,
            "User-Agent": USER_AGENT,
        })
        deadline = time.monotonic() + self.timeout
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                limit = max_bytes + 1
                chunks: list[bytes] = []
                total = 0
                while total < limit:
                    if time.monotonic() > deadline:
                        raise TimeoutError("timed out")
                    chunk = resp.read(min(_READ_CHUNK, limit - total))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                return b"".join(chunks)
        except urllib.error.HTTPError as err:
            raise _classify_http_error(err) from None
        except ValueError:
            raise KarakeepError("unreachable", "Invalid Karakeep URL or API key.") from None
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, socket.timeout, OSError) as err:
            reason = getattr(err, "reason", err)
            raise KarakeepError("unreachable", f"Can't reach Karakeep: {reason}") from None


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    try:
        port = _DEFAULT_PORTS.get(scheme) if parts.port is None else parts.port
    except ValueError:
        port = None
    return scheme, (parts.hostname or "").lower(), port


def _keeps_credentials(old_url: str, new_url: str) -> bool:
    """Same origin, or the same host upgraded from http:80 to https:443."""
    old, new = _origin(old_url), _origin(new_url)
    if not old[1] or old[2] is None or new[2] is None:
        return False  # unparsable origin: fail closed
    return old == new or (old[1] == new[1] and old[0::2] == ("http", 80) and new[0::2] == ("https", 443))


class _SameOriginAuthRedirects(urllib.request.HTTPRedirectHandler):
    """Follows http(s) redirects only, drops the API Key whenever one leaves the
    Instance's origin (e.g. ``/assets/{id}`` -> S3/R2), and refuses unsafe targets
    via ``app.net_guard`` (link-local/metadata always blocked; cross-origin hops
    must be public)."""

    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            scheme = urllib.parse.urlsplit(newurl).scheme.lower()
        except ValueError:
            return None
        if scheme not in _DEFAULT_PORTS:
            return None  # urllib then raises the 3xx as an HTTPError
        same_origin = _keeps_credentials(req.full_url, newurl)
        try:
            from app.net_guard import BlockedURLError, assert_operator_url, assert_public_url

            if same_origin:
                assert_operator_url(newurl)
            else:
                assert_public_url(newurl)
        except BlockedURLError:
            return None
        except ImportError:
            if _is_forbidden_ip_literal(urllib.parse.urlsplit(newurl).hostname or ""):
                return None
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and not same_origin:
            new.remove_header("Authorization")
        return new


def _classify_http_error(err: urllib.error.HTTPError) -> KarakeepError:
    try:
        body = err.read(500).decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - body is best-effort detail only
        body = ""
    try:  # Karakeep sends text/plain errors; tolerate a JSON {message} too
        parsed = json.loads(body)
        if isinstance(parsed, dict) and isinstance(parsed.get("message"), str):
            body = parsed["message"]
    except (json.JSONDecodeError, ValueError):
        pass
    kind = {401: "unauthorized", 403: "forbidden", 404: "not_found"}.get(err.code, "other")
    return KarakeepError(kind, body or f"HTTP {err.code}", status=err.code)


def client_for(instance: dict[str, Any], timeout: float = MAX_TIMEOUT) -> KarakeepClient:
    """A ``KarakeepClient`` for an Instance dict from ``get_instance``."""
    return KarakeepClient(instance["base_url"], instance["api_key"], timeout=timeout)


# --------------------------------------------------------------------------- admin page

def blueprint() -> Blueprint:
    bp = Blueprint("karakeep_core_admin", __name__, template_folder="templates")

    @bp.get("/")
    def index() -> str:
        return render_template("karakeep_core/index.html", instances=list_instances())

    @bp.post("/instances")
    def create() -> Response:
        form = _instance_form(key_required=True)
        if form is None:
            return redirect(url_for("karakeep_core_admin.index"))
        with _STORAGE_LOCK:
            items = _load()
            items.append({"id": secrets.token_hex(6), **form})
            _save(items)
        flash(f"Added Instance '{form['name']}'.", "ok")
        return redirect(url_for("karakeep_core_admin.index"))

    @bp.post("/instances/<instance_id>")
    def update(instance_id: str) -> Response:
        with _STORAGE_LOCK:
            items = _load()
            item = _find(items, instance_id)
            form = _instance_form(key_required=False)
            if form is None:
                return redirect(url_for("karakeep_core_admin.index"))
            if not form["api_key"]:  # blank keeps the stored key, so the form never echoes it
                if _origin(form["base_url"]) != _origin(str(item.get("base_url") or "")):
                    flash("Re-enter the API Key when changing the Instance URL.", "warn")
                    return redirect(url_for("karakeep_core_admin.index"))
                del form["api_key"]
            item.update(form)
            _save(items)
        flash(f"Saved Instance '{form['name']}'.", "ok")
        return redirect(url_for("karakeep_core_admin.index"))

    @bp.post("/instances/<instance_id>/delete")
    def delete(instance_id: str) -> Response:
        with _STORAGE_LOCK:
            items = _load()
            item = _find(items, instance_id)
            _save([i for i in items if i is not item])
        flash(f"Removed Instance '{item.get('name') or instance_id}'.", "ok")
        return redirect(url_for("karakeep_core_admin.index"))

    @bp.post("/instances/<instance_id>/test")
    def test(instance_id: str) -> Response:
        instance = get_instance(instance_id)
        if instance is None:
            abort(404)
        name = instance["name"]
        try:  # not /users/me: it needs users:read, which a minimal read-only key lacks
            client_for(instance).get_json("/bookmarks", {"limit": 1, "includeContent": "false"})
        except KarakeepError as err:
            flash(*_connection_problem(name, err))
        else:
            flash(f"Connected to {name}: the URL and API Key work.", "ok")
        return redirect(url_for("karakeep_core_admin.index"))

    return bp


def _is_forbidden_ip_literal(host: str) -> bool:
    """True for link-local (cloud metadata), multicast or unspecified IP literals."""
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_link_local or ip.is_multicast or ip.is_unspecified


def _instance_form(key_required: bool) -> dict[str, str] | None:
    """The posted Instance fields, base URL normalised; flashes and returns ``None`` if invalid."""
    name = (request.form.get("name") or "").strip()
    base_url = normalise_base_url(request.form.get("base_url") or "")
    api_key = (request.form.get("api_key") or "").strip()
    if not name or not base_url or (key_required and not api_key):
        flash("Name, base URL and API Key are all required." if key_required
              else "Name and base URL are required.", "warn")
        return None
    if api_key and any(ord(c) < 0x20 or ord(c) >= 0x7F for c in api_key):
        flash("The API Key must contain printable ASCII characters only.", "warn")
        return None
    try:
        parts = urllib.parse.urlsplit(base_url)
        _ = parts.port
    except ValueError:
        flash("The base URL must start with http:// or https://, "
              "e.g. http://192.168.1.20:3000 or https://cloud.karakeep.com.", "warn")
        return None
    if (parts.scheme.lower() not in ("http", "https") or not parts.hostname
            or parts.username or parts.password or parts.query or parts.fragment
            or _is_forbidden_ip_literal(parts.hostname)):
        flash("The base URL must start with http:// or https://, "
              "e.g. http://192.168.1.20:3000 or https://cloud.karakeep.com.", "warn")
        return None
    return {"name": name, "base_url": base_url, "api_key": api_key}


def _connection_problem(name: str, err: KarakeepError) -> tuple[str, str]:
    """(flash message, category) for a failed Test connection; never mentions the key itself."""
    if err.kind == "unreachable":
        return (f"Can't reach {name}: check the base URL and that the Karakeep Instance is up "
                f"and reachable from Tesserae. ({err.message})", "error")
    if err.kind == "unauthorized":
        return (f"{name} answered, but the API Key was rejected: paste a valid key.", "error")
    if err.kind == "forbidden":
        return (f"{name} accepted the API Key, but the key is missing a scope: {err.message}", "warn")
    if err.kind == "not_found":
        return (f"{name} answered, but not like Karakeep's API: check the base URL.", "error")
    return f"{name} answered with an unexpected error: {err.message}", "error"


def _find(items: list[dict[str, Any]], instance_id: str) -> dict[str, Any]:
    for item in items:
        if item["id"] == instance_id:
            return item
    abort(404)
