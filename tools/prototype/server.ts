#!/usr/bin/env bun
// Prototype server for karakeep_bookmarks: renders the widget with Tesserae's own files, no
// Tesserae server needed.
//
//   TESSERAE_DIR=~/path/to/tesserae bun tools/prototype/server.ts [--port 4321]
//
// Everything visual comes from the Tesserae checkout, unmodified: static/ (Spectra tokens and
// themes, widget styles, typographic styles, Phosphor icons, composer.js) and the bundled
// fonts. Each preview cell is a copy of templates/compose.html's cell markup, mounted by the
// real composer.js, which imports this repo's karakeep_bookmarks/client.js (served live, so
// edits show on the next reload; the page polls and reloads by itself).
//
// Data is sample payloads (sample.ts) in the shape server.py returns; Karakeep is never called.

import { existsSync, readFileSync, statSync } from "node:fs";
import { join, resolve, sep } from "node:path";
import { buildPayload, type Options } from "./sample.ts";

const HERE = import.meta.dir;
const REPO = resolve(HERE, "../..");
const WIDGET = "karakeep_bookmarks";

const args = process.argv.slice(2);
const argValue = (name: string) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : undefined;
};
const tesseraeDir = resolve(
  (argValue("--tesserae") ?? process.env.TESSERAE_DIR ?? "").replace(/^~(?=\/)/, process.env.HOME ?? "~"),
);
if (!existsSync(join(tesseraeDir, "static/style/spectra-tokens.css")) || !existsSync(join(tesseraeDir, "static/composer.js"))) {
  console.error("Point TESSERAE_DIR (or --tesserae) at a Tesserae checkout, e.g.\n"
    + "  TESSERAE_DIR=~/dev/tesserae bun tools/prototype/server.ts");
  process.exit(2);
}
const port = Number(argValue("--port") ?? 4321);

// Same cell sizes as Tesserae's /_test/render (app/composer.py SIZE_DIMENSIONS).
const SIZES: Record<string, [number, number]> = { xs: [180, 180], sm: [380, 240], md: [640, 400], lg: [1200, 800] };

// Theme and style ids straight from Tesserae's stylesheets, so the list follows the checkout.
function blockIds(file: string, attr: string): string[] {
  const css = readFileSync(join(tesseraeDir, "static/style", file), "utf8");
  const ids = [...css.matchAll(new RegExp(`^\\[data-${attr}="([a-z0-9-]+)"\\]`, "gm"))].map((m) => m[1]);
  return [...new Set(ids)];
}
const meta = () => ({
  themes: blockIds("spectra-tokens.css", "theme"),
  styles: blockIds("spectra-styles.css", "style"),
  sizes: SIZES,
  tesserae: tesseraeDir,
});

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
const bool = (v: string | null) => v === "1" || v === "true";

function strings(locale: string): Record<string, string> {
  const en = JSON.parse(readFileSync(join(REPO, WIDGET, "strings/en.json"), "utf8"));
  const file = join(REPO, WIDGET, `strings/${locale}.json`);
  return locale !== "en" && existsSync(file) ? { ...en, ...JSON.parse(readFileSync(file, "utf8")) } : en;
}

// One cell, as templates/compose.html renders it for /_test/render (corner radius 0, no zoom).
function frame(q: URLSearchParams): string {
  const theme = q.get("theme") || "light";
  const style = q.get("style") || "standard";
  const locale = q.get("locale") || "en";
  const [w, h] = SIZES[q.get("size") || "md"] ?? [Number(q.get("w")) || 640, Number(q.get("h")) || 400];
  const options: Options = {
    source: q.get("source") || "all",
    display: q.get("display") || "list",
    state: q.get("state") || "ok",
    items: Number(q.get("items") ?? 12),
    show_tags: bool(q.get("show_tags")),
    show_summary: bool(q.get("show_summary")),
    show_favicon: bool(q.get("show_favicon")),
    show_thumbnails: bool(q.get("show_thumbnails")),
    title: q.get("title") || "",
  };
  const attr = (v: unknown) => esc(JSON.stringify(v));
  return `<!doctype html>
<html lang="${esc(locale)}">
<head>
  <meta charset="utf-8">
  <title>${esc(`${WIDGET} · ${theme} · ${style}`)}</title>
  <script>window.TESSERAE_URL_PREFIX = "";</script>
  <link rel="stylesheet" href="/static/icons/phosphor/regular/style.css">
  <link rel="stylesheet" href="/static/icons/phosphor/bold/style.css">
  <link rel="stylesheet" href="/static/icons/phosphor/fill/style.css">
  <link rel="stylesheet" href="/static/icons/phosphor/duotone/style.css">
  <link rel="stylesheet" href="/static/style/spectra-tokens.css">
  <link rel="stylesheet" href="/static/style/spectra-styles.css">
  <style>
    html, body { margin: 0; padding: 0; }
    body { font-family: var(--font-family); background: var(--bg); color: var(--text-primary); }
    .panel { position: relative; width: ${w}px; height: ${h}px; overflow: hidden; background: var(--bg); }
    .cell { position: absolute; box-sizing: border-box; overflow: hidden; border-radius: 0px; --cell-corner-radius: 0px; }
    .cell-content { position: absolute; top: 0; left: 0; width: calc(100% / var(--c-zoom, 1));
      height: calc(100% / var(--c-zoom, 1)); transform: scale(var(--c-zoom, 1)); transform-origin: top left;
      container-type: size; }
    .cell.error { outline: 2px solid var(--accent-1); outline-offset: -2px; }
  </style>
</head>
<body data-for-push="0" data-theme="${esc(theme)}" data-style="${esc(style)}">
  <div class="panel">
    <div class="cell" data-cell-id="proto" data-cell-index="1" data-plugin="${WIDGET}" data-fragment="full"
         data-options='${attr({ ...options, items: undefined, state: undefined })}'
         data-data='${attr(buildPayload(options))}'
         data-cell-w="${w}" data-cell-h="${h}" data-panel-w="${w}" data-panel-h="${h}"
         data-font-family="" data-cell-zoom="1" data-locale="${esc(locale)}"
         data-strings='${attr(strings(locale))}'
         style="left: 0px; top: 0px; width: ${w}px; height: ${h}px; --c-zoom: 1;">
      <div class="cell-content"></div>
    </div>
  </div>
  <script type="module" src="/static/composer.js"></script>
</body>
</html>`;
}

// Serve a file under root only (no ../ escapes), uncached so edits show on reload.
function serveFrom(root: string, rel: string): Response {
  const path = resolve(root, decodeURIComponent(rel));
  if (path !== root && !path.startsWith(root + sep)) return new Response("Forbidden", { status: 403 });
  if (!existsSync(path) || !statSync(path).isFile()) return new Response("Not found", { status: 404 });
  return new Response(Bun.file(path), { headers: { "Cache-Control": "no-store" } });
}

// Changes whenever the widget's client.js or strings change: the page polls it to reload.
function version(): string {
  const files = [join(REPO, WIDGET, "client.js"), join(REPO, WIDGET, "strings/en.json"), join(HERE, "index.html"), join(HERE, "sample.ts")];
  return files.map((f) => (existsSync(f) ? statSync(f).mtimeMs : 0)).join("-");
}

Bun.serve({
  port,
  hostname: "127.0.0.1",
  fetch(req) {
    const url = new URL(req.url);
    const p = url.pathname;
    const html = { headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } };
    if (p === "/") return new Response(Bun.file(join(HERE, "index.html")), html);
    if (p === "/frame") return new Response(frame(url.searchParams), html);
    if (p === "/api/meta") return Response.json(meta());
    if (p === "/api/version") return Response.json({ version: version() });
    if (p.startsWith("/static/")) return serveFrom(join(tesseraeDir, "static"), p.slice("/static/".length));
    if (p.startsWith(`/plugins/${WIDGET}/`)) return serveFrom(join(REPO, WIDGET), p.slice(`/plugins/${WIDGET}/`.length));
    // Bundled fonts (spectra-styles.css loads them from ../../plugins/fonts_core/static/...).
    if (p.startsWith("/plugins/fonts_core/")) return serveFrom(join(tesseraeDir, "plugins/fonts_core"), p.slice("/plugins/fonts_core/".length));
    return new Response("Not found", { status: 404 });
  },
});
console.log(`Karakeep widget prototype: http://127.0.0.1:${port}/  (Tesserae: ${tesseraeDir})`);
