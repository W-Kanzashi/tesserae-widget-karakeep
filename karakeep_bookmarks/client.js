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

  const typeLabels = {
    note: t("domain_note", "note"),
    image: t("domain_image", "image"),
    pdf: t("domain_pdf", "PDF"),
  };
  const items = Array.isArray(data.items) ? data.items : [];
  const rows = items.map((it, i) => {
    const where = it.type === "link" ? it.domain : typeLabels[it.type] || it.domain;
    const when = ago(it.created_at, locale);
    const meta = where && when
      ? `<span class="kk-where">${esc(where)} · </span>${esc(when)}`
      : esc(where || when);
    return `
      <div class="list-row${i % 2 ? " is-zebra" : ""}">
        <div class="list-lead">
          <i class="ph-bold ph-${TYPE_ICONS[it.type] || "bookmark-simple"}" aria-hidden="true"></i>
          <span class="list-title">${esc(it.title)}</span>
        </div>
        <span class="list-meta">${meta}</span>
      </div>`;
  }).join("");

  // Demo Bookmarks (no Instance yet): a small hint saying what to do next.
  const meta = data.demo
    ? `<span class="w-title-meta" title="${esc(t("not_configured_help", "Add a Karakeep Instance under Plugins → Karakeep Core"))}">${esc(t("not_configured", "not configured"))}</span>`
    : "";

  shadow.innerHTML = shell(SOURCE_ICONS[data.source] || "bookmarks-simple", header(data, t),
    rows
      ? `<div class="w-body list-body">${rows}</div>`
      : `<div class="w-body"><p class="u-muted">${esc(t("empty", "Nothing here yet."))}</p></div>`,
    meta);
  fitRows(shadow);
}
