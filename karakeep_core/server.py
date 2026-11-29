"""karakeep_core: the shared Karakeep Instances of the Karakeep Widget Family.

A Tesserae ``data`` plugin (no widget). It owns the list of Karakeep Instances
(ADR 0001), persisted as ``instances.json`` in this plugin's data dir, and an
admin page at ``/plugins/karakeep_core/`` to add and list them.

Public interface (widgets reach it per call through the live plugin registry,
``current_app.config["PLUGIN_REGISTRY"].get("karakeep_core").server_module``;
never import this module or cache it). Keep these signatures stable — future
widgets (``karakeep_feeds``, ``karakeep_stats``) reuse them:

- ``list_instances()`` -> ``[{"id", "name", "base_url"}]`` in admin-page order.
  Never includes the API Key.
- ``get_instance(instance_id)`` -> ``{"id", "name", "base_url", "api_key"}`` or
  ``None``. Server-side use only: never put the result in a render payload.

Functions taking ``data_dir=None`` read the core's data dir from the registry
inside an app context; pass ``data_dir`` explicitly to use them without one.
"""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from werkzeug.wrappers import Response

PLUGIN_ID = "karakeep_core"
_INSTANCES_FILE = "instances.json"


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


# --------------------------------------------------------------------------- admin page

def blueprint() -> Blueprint:
    bp = Blueprint("karakeep_core_admin", __name__, template_folder="templates")

    @bp.get("/")
    def index() -> str:
        return render_template("karakeep_core/index.html", instances=list_instances())

    @bp.post("/instances")
    def create() -> Response:
        name = (request.form.get("name") or "").strip()
        base_url = (request.form.get("base_url") or "").strip()
        api_key = (request.form.get("api_key") or "").strip()
        if not (name and base_url and api_key):
            flash("Name, base URL and API Key are all required.", "warn")
            return redirect(url_for("karakeep_core_admin.index"))
        items = _load()
        items.append({"id": secrets.token_hex(6), "name": name, "base_url": base_url, "api_key": api_key})
        _save(items)
        flash(f"Added Instance '{name}'.", "ok")
        return redirect(url_for("karakeep_core_admin.index"))

    return bp
