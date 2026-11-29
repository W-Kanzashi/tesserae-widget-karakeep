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
  delegate here). ``"instances"`` lists Instances, or one ``note: True`` hint row
  when there are none; unknown names give ``[]``. ``options`` is the cell's
  saved options (Tesserae ≥ 0.514) and may be empty.
- ``client_for(instance, timeout=4.0)`` -> ``KarakeepClient`` for an Instance
  returned by ``get_instance``.
- ``KarakeepClient(base_url, api_key, timeout=4.0)``: thin read-only client for
  Karakeep's REST API. ``.get_json(path, params=None)`` does
  ``GET {base}/api/v1{path}?{params}`` with ``Authorization: Bearer <key>`` and a
  Tesserae User-Agent and returns the parsed JSON. The base URL may be given with
  or without a trailing slash or ``/api/v1``. ``timeout`` is per request and capped
  at ``MAX_TIMEOUT`` (4 s) so a page of cells stays inside Tesserae's 12 s
  hydration budget. Environment proxies are ignored (no env reads).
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

import json
import os
import secrets
import socket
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
USER_AGENT = "tesserae/0.1 (+karakeep_core)"
ERROR_KINDS = ("unreachable", "unauthorized", "forbidden", "not_found", "other")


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
    tmp.write_text(json.dumps({"instances": items}, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)  # holds API Keys in plain text (ADR 0001)
    os.replace(tmp, path)  # atomic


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
        return rows or [{"value": "", "label": "Add a Karakeep Instance under Plugins → Karakeep Core.",
                         "note": True}]
    return []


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
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}/api/v1/{path.lstrip('/')}"
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        })
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as err:
            raise _classify_http_error(err) from None
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, ValueError) as err:
            reason = getattr(err, "reason", err)
            raise KarakeepError("unreachable", f"Can't reach Karakeep: {reason}") from None
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise KarakeepError("other", "Not a Karakeep API response (is the base URL right?)",
                                status=200) from None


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
        items = _load()
        items.append({"id": secrets.token_hex(6), **form})
        _save(items)
        flash(f"Added Instance '{form['name']}'.", "ok")
        return redirect(url_for("karakeep_core_admin.index"))

    @bp.post("/instances/<instance_id>")
    def update(instance_id: str) -> Response:
        items = _load()
        item = _find(items, instance_id)
        form = _instance_form(key_required=False)
        if form is None:
            return redirect(url_for("karakeep_core_admin.index"))
        if not form["api_key"]:  # blank keeps the stored key, so the form never echoes it
            del form["api_key"]
        item.update(form)
        _save(items)
        flash(f"Saved Instance '{form['name']}'.", "ok")
        return redirect(url_for("karakeep_core_admin.index"))

    @bp.post("/instances/<instance_id>/delete")
    def delete(instance_id: str) -> Response:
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


def _instance_form(key_required: bool) -> dict[str, str] | None:
    """The posted Instance fields, base URL normalised; flashes and returns ``None`` if invalid."""
    name = (request.form.get("name") or "").strip()
    base_url = normalise_base_url(request.form.get("base_url") or "")
    api_key = (request.form.get("api_key") or "").strip()
    if not name or not base_url or (key_required and not api_key):
        flash("Name, base URL and API Key are all required." if key_required
              else "Name and base URL are required.", "warn")
        return None
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        flash("The base URL must start with http:// or https://, "
              "e.g. http://192.168.1.20:3000 or https://cloud.karakeep.com.", "warn")
        return None
    return {"name": name, "base_url": base_url, "api_key": api_key}


def _connection_problem(name: str, err: KarakeepError) -> tuple[str, str]:
    """(flash message, category) for a failed Test connection; never mentions the key itself."""
    if err.kind == "unreachable":
        return (f"Can't reach {name}: check the base URL and that the server is up "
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
