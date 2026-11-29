#!/usr/bin/env python3
"""Dev preview: render karakeep_bookmarks cells from a real Karakeep.

Reads ``KARAKEEP_URL`` / ``KARAKEEP_API_KEY`` (see tools/devenv.py; production
code never does). Two modes:

    python tools/dev_preview.py [--size xs|sm|md|lg ...] [--opts JSON]
        Print the render payload ``fetch()`` returns at each size, as JSON keyed
        by size. Runs the real plugin modules in a throwaway host (temp data dir);
        no Tesserae needed.

    python tools/dev_preview.py --tesserae-data-root DIR [--host URL] [--size …] [--opts JSON]
        Add the Instance to the karakeep_core of a local Tesserae whose data root
        is DIR (``<repo>/data`` by default, or ``$TESSERAE_DATA_ROOT``), through the
        core's own admin route, reusing it if one with the same base URL exists.
        Then print one ``/_test/render`` URL per size, with the cell's ``instance``
        option set to it. Open them on a ``tesserae --dev`` host.

Exits 2 when the variables are unset. Needs Flask (dev requirements).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import tempfile
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

from flask import Flask

from devenv import HOW_TO, RealInstance, real_instance

ROOT = Path(__file__).resolve().parent.parent
CORE, WIDGET = "karakeep_core", "karakeep_bookmarks"
# Cell dimensions Tesserae's /_test/render uses for each size name.
SIZES = {"xs": (180, 180), "sm": (380, 240), "md": (640, 400), "lg": (1200, 800)}
PANEL = (1200, 800)
INSTANCE_NAME = "Dev (KARAKEEP_URL)"
DEFAULT_HOST = "http://127.0.0.1:8765"


def _load_server(plugin_id: str):
    """Load <plugin>/server.py by path, the way Tesserae's plugin loader does."""
    spec = importlib.util.spec_from_file_location(
        f"_tesserae_plugins.{plugin_id}.server", ROOT / plugin_id / "server.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class _Registry:
    def __init__(self, plugins: dict) -> None:
        self.plugins = plugins

    def get(self, plugin_id: str):
        return self.plugins.get(plugin_id)


def _host(data_root: Path) -> Flask:
    """A minimal Tesserae-like host: registry + core admin blueprint, data under data_root/plugins."""
    plugins = {}
    for pid in (CORE, WIDGET):
        data_dir = data_root / "plugins" / pid
        data_dir.mkdir(parents=True, exist_ok=True)
        plugins[pid] = SimpleNamespace(id=pid, path=ROOT / pid, data_dir=data_dir,
                                       server_module=_load_server(pid))
    app = Flask("dev_preview")
    app.config.update(SECRET_KEY="dev-preview", PLUGIN_REGISTRY=_Registry(plugins))
    app.register_blueprint(plugins[CORE].server_module.blueprint(), url_prefix=f"/plugins/{CORE}")
    return app


def _ensure_instance(app: Flask, real: RealInstance) -> str:
    """Id of the core Instance at ``real.base_url``; added via the admin route if missing."""
    core = app.config["PLUGIN_REGISTRY"].get(CORE).server_module
    wanted = core.normalise_base_url(real.base_url)  # the core stores base URLs normalised
    with app.app_context():
        for inst in core.list_instances():
            if core.normalise_base_url(inst["base_url"]) == wanted:
                return inst["id"]
        r = app.test_client().post(f"/plugins/{CORE}/instances", data={
            "name": INSTANCE_NAME, "base_url": real.base_url, "api_key": real.api_key})
        if r.status_code != 302:
            raise SystemExit(f"karakeep_core refused the Instance (HTTP {r.status_code})")
        return core.list_instances()[-1]["id"]


def payloads(app: Flask, sizes: list[str], options: dict) -> dict:
    widget = app.config["PLUGIN_REGISTRY"].get(WIDGET)
    out = {}
    for size in sizes:
        w, h = SIZES[size]
        ctx = {"data_dir": str(widget.data_dir), "cell_w": w, "cell_h": h,
               "panel_w": PANEL[0], "panel_h": PANEL[1], "preview": True, "fresh": True}
        with app.app_context():
            out[size] = widget.server_module.fetch(dict(options), {}, ctx=ctx)
    return out


def render_urls(host: str, sizes: list[str], options: dict) -> list[str]:
    opts = json.dumps(options)
    return [f"{host.rstrip('/')}/_test/render?" + urllib.parse.urlencode(
        {"plugin": WIDGET, "size": size, "opts": opts}, quote_via=urllib.parse.quote)
        for size in sizes]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--size", action="append", choices=list(SIZES),
                    help="size(s) to render (repeatable; default all four)")
    ap.add_argument("--opts", default="{}", help="cell options as JSON, e.g. '{\"source\": \"all\"}'")
    ap.add_argument("--tesserae-data-root", type=Path,
                    help="register the Instance in this Tesserae data root and print /_test/render URLs")
    ap.add_argument("--host", default=DEFAULT_HOST, help=f"Tesserae base URL for the URLs ({DEFAULT_HOST})")
    args = ap.parse_args(argv)

    real = real_instance()
    if real is None:
        print(f"dev_preview: {HOW_TO} (KARAKEEP_URL=https://karakeep.example "
              "KARAKEEP_API_KEY=ak2_…)", file=sys.stderr)
        return 2
    try:
        options = json.loads(args.opts)
    except json.JSONDecodeError as err:
        ap.error(f"--opts is not JSON: {err}")
    if not isinstance(options, dict):
        ap.error("--opts must be a JSON object")
    sizes = args.size or list(SIZES)

    if args.tesserae_data_root:
        app = _host(args.tesserae_data_root)
        instance_id = _ensure_instance(app, real)
        print(f"Instance {instance_id} -> {real.base_url} in {args.tesserae_data_root}/plugins/{CORE}")
        for url in render_urls(args.host, sizes, {**options, "instance": instance_id}):
            print(url)
        return 0

    with tempfile.TemporaryDirectory(prefix="karakeep-dev-preview-") as tmp:
        app = _host(Path(tmp))
        instance_id = _ensure_instance(app, real)
        out = payloads(app, sizes, {"instance": instance_id, **options})
    json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
