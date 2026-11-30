// karakeep_bookmarks — presentational only.
// Renders the payload from server.py fetch() into the shadow root: no fetching, no
// globals, every user-facing string through t(), every dynamic value through esc(),
// colours from theme tokens only (via Tesserae's widget stylesheet).

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const TYPE_ICONS = { link: "link", note: "note", image: "image", pdf: "file-pdf" };

// "3h ago" in the panel's locale (Intl; no hand-rolled units).
function ago(iso, locale) {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "";
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto", style: "narrow" });
  const s = Math.round((ms - Date.now()) / 1000); // negative = past
  const a = Math.abs(s);
  if (a < 3600) return rtf.format(Math.round(s / 60), "minute");
  if (a < 86400) return rtf.format(Math.round(s / 3600), "hour");
  if (a < 30 * 86400) return rtf.format(Math.round(s / 86400), "day");
  if (a < 365 * 86400) return rtf.format(Math.round(s / (30 * 86400)), "month");
  return rtf.format(Math.round(s / (365 * 86400)), "year");
}

// "2h" / "3d": the age of a stale payload, compact, in the panel's locale (Intl units).
function staleAge(seconds, locale) {
  const s = Math.max(0, Number(seconds) || 0);
  const [n, unit] = s < 3600 ? [Math.max(1, Math.round(s / 60)), "minute"]
    : s < 86400 ? [Math.round(s / 3600), "hour"]
    : [Math.round(s / 86400), "day"];
  return new Intl.NumberFormat(locale, { style: "unit", unit, unitDisplay: "narrow" }).format(n);
}

function errorMessage(data, t) {
  const known = {
    core_missing: t("err_core_missing", "Karakeep Core is not installed or is disabled"),
    instance_missing: t("err_instance_missing", "This Karakeep Instance no longer exists"),
    list_unset: t("err_list_unset", "Choose a List in this cell's options"),
    list_missing: t("err_list_missing", "This List no longer exists. Pick another one in this cell's options"),
    tag_unset: t("err_tag_unset", "Choose a Tag in this cell's options"),
    tag_missing: t("err_tag_missing", "This Tag no longer exists. Pick another one in this cell's options"),
    feed_unset: t("err_feed_unset", "Choose a Feed in this cell's options"),
    feed_missing: t("err_feed_missing", "This Feed no longer exists. Pick another one in this cell's options"),
    feed_unsearchable: t("err_feed_unsearchable", "Karakeep can't search a Feed whose name contains a double quote. Rename the Feed in Karakeep"),
    query_unset: t("err_query_unset", "Type a Search Query in this cell's options"),
    search_unavailable: t("err_search_unavailable", "Search isn't available on this Karakeep (is Meilisearch configured?)"),
    unreachable: t("err_unreachable", "Can't reach Karakeep"),
    unauthorized: t("err_unauthorized", "API key rejected"),
    forbidden: t("err_forbidden", "API key lacks a required scope"),
    not_found: t("err_not_found", "Not found on Karakeep"),
    other: t("err_other", "Karakeep returned an error"),
  };
  // Host-made errors (timeout, capability) carry no error_code: show them as-is.
  return known[data.error_code] || String(data.error);
}

// Header: the Title option if set, else the Source's name ("Favourites", the List name, "#tag",
// "Feed: <name>" / "All feeds", the Search Query itself).
function header(data, t) {
  if (data.title) return String(data.title);
  const name = String(data.source_name ?? "");
  if (data.source === "favourites") return t("source_favourites", "Favourites");
  if (data.source === "list" && name) return name;
  if (data.source === "tag" && name) return `#${name}`;
  if (data.source === "feed") {
    return name ? t("source_feed", "Feed: {name}").replace("{name}", () => name) : t("source_all_feeds", "All feeds");
  }
  if (data.source === "search" && name) return name;
  return t("source_all", "Bookmarks");
}

const SOURCE_ICONS = { favourites: "star", list: "list-bullets", tag: "tag", feed: "rss", search: "magnifying-glass" };

// The demo payload (no Instance yet) is sample content, translated like any panel text;
// keyed by the demo item id ("demo-1"…).
function demoTitles(t) {
  return {
    "demo-1": t("demo_title_1", "The Grug Brained Developer"),
    "demo-2": t("demo_title_2", "Ideas for the weekend trip"),
    "demo-3": t("demo_title_3", "Self-hosting your bookmarks with Karakeep"),
    "demo-4": t("demo_title_4", "Whiteboard sketch - sprint planning.png"),
    "demo-5": t("demo_title_5", "Router manual (RT-AX58U).pdf"),
    "demo-6": t("demo_title_6", "How SQLite scales read concurrency"),
    "demo-7": t("demo_title_7", "Books to read next"),
    "demo-8": t("demo_title_8", "A visual guide to CSS grid"),
  };
}

// Only inline images made by server.py are ever used as <img src> (never a remote URL).
const inlineImage = (uri) => (typeof uri === "string" && uri.startsWith("data:image/") ? uri : "");

// "12" / "1,234" / "500+": the Count in the panel's locale (Intl). ``capped`` = paging stopped
// early (500 cap or the fetch budget), so the number is a lower bound.
function countText(data, t, locale) {
  const n = Math.max(0, Math.floor(Number(data.count) || 0));
  const num = new Intl.NumberFormat(locale).format(n);
  return data.capped ? t("count_capped", "{n}+").replace("{n}", () => num) : num;
}

// Drop trailing rows until the list fits the cell (the shell clips but never trims).
function fitRows(shadow) {
  const body = shadow.querySelector(".list-body");
  if (!body) return;
  const rows = body.querySelectorAll(".list-row");
  for (let i = rows.length - 1; i > 0 && body.scrollHeight > body.clientHeight + 1; i--) rows[i].remove();
}

export default function render(shadow, ctx) {
  const t = typeof ctx?.t === "function" ? ctx.t : (_key, fallback) => fallback;
  const locale = ctx?.locale || "en";
  const size = ["xs", "sm", "md", "lg"].includes(ctx?.cell?.size) ? ctx.cell.size : "md";
  const data = ctx?.data ?? {};
  // Layout-only tweaks (no colours): long titles never push the meta out, a long domain never
  // takes more than ~half the row; at xs keep only the age. fitRows() trims rows that don't fit.
  const css = `<link rel="stylesheet" href="/static/style/spectra-widgets.css">
    <style>
      .list-row { grid-template-columns: minmax(0, 1fr) fit-content(45%); }
      .list-lead .ph-bold { flex: none; }
      .list-meta { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
      .size-xs .kk-where { display: none; }
      .list-row.has-thumb { grid-template-columns: auto minmax(0, 1fr) fit-content(40%); }
      .kk-main { min-width: 0; }
      .kk-thumb { width: 4.5em; height: 3em; object-fit: cover; border-radius: 0.25em; }
      .kk-favicon { width: 1em; height: 1em; flex: none; object-fit: contain; }
      .kk-summary { margin: 0.15em 0 0; font-size: 0.85em; line-height: 1.25;
        display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
      .kk-caption { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .kk-tags { font-size: 0.8em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    </style>`;
  const shell = (icon, title, body, meta = "") => `${css}
    <div class="w size-${size}" data-widget="karakeep_bookmarks">
      <div class="w-title"><i class="ph-bold ph-${icon}" aria-hidden="true"></i><h3>${esc(title)}</h3>${meta}</div>
      ${body}
    </div>`;

  // Overwrite (never append): the renderer may call render() twice.
  if (data.error) {
    shadow.innerHTML = shell("warning-circle", t("title", "Karakeep"),
      `<div class="w-body"><p class="u-muted">${esc(errorMessage(data, t))}</p></div>`);
    return;
  }

  // Stale (Karakeep failed, last good data shown): "stale · 2h", the reason as a tooltip.
  // Demo (no Instance yet): a small hint saying what to do next.
  const meta = data.demo
    ? `<span class="w-title-meta" title="${esc(t("not_configured_help", "Add a Karakeep Instance under Plugins → Karakeep Core"))}">${esc(t("not_configured", "not configured"))}</span>`
    : data.stale
      ? `<span class="w-title-meta" title="${esc(errorMessage({ error_code: data.stale.error_code, error: "" }, t))}">${esc(t("stale", "stale"))} · ${esc(staleAge(data.stale.age_s, locale))}</span>`
      : "";
  const icon = SOURCE_ICONS[data.source] || "bookmarks-simple";

  // Count (and always at xs, even if a List payload arrives): big number + the Source's name.
  if (data.display === "count" || size === "xs") {
    const counted = Number.isFinite(Number(data.count)) ? data : { count: Array.isArray(data.items) ? data.items.length : 0 };
    shadow.innerHTML = shell(icon, t("title", "Karakeep"), `
      <div class="w-body stat-body">
        <div class="stat-value">${esc(countText(counted, t, locale))}</div>
        <div class="stat-caption kk-caption">${esc(header(data, t))}</div>
      </div>`, meta);
    return;
  }

  const typeLabels = {
    note: t("domain_note", "note"),
    image: t("domain_image", "image"),
    pdf: t("domain_pdf", "PDF"),
  };
  const items = Array.isArray(data.items) ? data.items : [];
  const demo = data.demo ? demoTitles(t) : {};
  const roomy = size === "md" || size === "lg"; // thumbnails never at xs/sm
  const rows = items.map((it, i) => {
    const where = it.type === "link" ? it.domain : typeLabels[it.type] || it.domain;
    const when = ago(it.created_at, locale);
    const meta = where && when
      ? `<span class="kk-where">${esc(where)} · </span>${esc(when)}`
      : esc(where || when);
    // Optional extras (cell toggles): only present in the payload when enabled.
    const favicon = inlineImage(it.favicon);
    const thumb = roomy ? inlineImage(it.thumbnail) : "";
    const tags = Array.isArray(it.tags) ? it.tags.filter((x) => String(x ?? "").trim()) : [];
    const summary = size !== "xs" ? String(it.summary ?? "").trim() : "";
    const icon = favicon
      ? `<img class="kk-favicon" src="${esc(favicon)}" alt="">`
      : `<i class="ph-bold ph-${TYPE_ICONS[it.type] || "bookmark-simple"}" aria-hidden="true"></i>`;
    const lead = `
        <div class="list-lead">
          ${icon}
          <span class="list-title">${esc(demo[it.id] ?? it.title)}</span>
        </div>`;
    const extra = (summary ? `<p class="kk-summary u-muted">${esc(summary)}</p>` : "")
      + (tags.length ? `<div class="kk-tags u-muted">${tags.map((x) => esc(`#${x}`)).join(" ")}</div>` : "");
    return `
      <div class="list-row${thumb ? " has-thumb" : ""}${i % 2 ? " is-zebra" : ""}">
        ${thumb ? `<img class="kk-thumb" src="${esc(thumb)}" alt="">` : ""}
        ${extra ? `<div class="kk-main">${lead}${extra}</div>` : lead}
        <span class="list-meta">${meta}</span>
      </div>`;
  }).join("");

  shadow.innerHTML = shell(icon, header(data, t),
    rows
      ? `<div class="w-body list-body">${rows}</div>`
      : `<div class="w-body"><p class="u-muted">${esc(t("empty", "Nothing here yet."))}</p></div>`,
    meta);
  fitRows(shadow);
}
