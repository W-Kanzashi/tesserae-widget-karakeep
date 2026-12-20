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

// Only inline PNG/JPEG data URIs made by server.py are ever used as <img src> (never a remote URL).
const _DATA_IMG_RE = /^data:image\/(?:png|jpeg);base64,[A-Za-z0-9+/=]+$/;
const inlineImage = (uri) => (typeof uri === "string" && _DATA_IMG_RE.test(uri) ? uri : "");

// "12" / "1,234" / "500+": the Count in the panel's locale (Intl). ``capped`` = paging stopped
// early (500 cap or the fetch budget), so the number is a lower bound.
function countText(data, t, locale) {
  const n = Math.max(0, Math.floor(Number(data.count) || 0));
  const num = new Intl.NumberFormat(locale).format(n);
  return data.capped ? t("count_capped", "{n}+").replace("{n}", () => num) : num;
}

// Tag chips: the soft accent fill reads well in some themes, but in others it matches the row
// background (paper, the zebra rows of most light themes) or its text is too faint. Measure the
// active theme's colours inside the shadow root and pick the first pairing that holds up:
// soft fill + accent text, soft fill + primary text, solid accent + on-accent, inverted.
// Thresholds: a fill must differ from every row background by 1.1:1; text needs 4.5:1 (WCAG AA).
function rgb(css) {
  const n = String(css).match(/[\d.]+/g)?.map(Number) ?? [];
  if (n.length < 3) return null;
  const [r, g, b, a = 1] = css.startsWith("color(") ? [n[0] * 255, n[1] * 255, n[2] * 255, n[3]] : n;
  return a === 0 ? null : [r, g, b];
}
function luminance([r, g, b]) {
  const f = (c) => ((c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}
const contrast = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
function pickChips(shadow) {
  const w = typeof shadow.querySelector === "function" ? shadow.querySelector(".w") : null;
  if (!w || !shadow.querySelector(".kk-tag") || typeof getComputedStyle !== "function") return;
  const probe = document.createElement("span");
  probe.hidden = true;
  w.append(probe);
  const token = (name) => { probe.style.color = `var(${name})`; return rgb(getComputedStyle(probe).color); };
  const accent = token("--accent-6"), soft = token("--accent-6-soft"), onAccent = token("--on-accent");
  const primary = token("--text-primary"), surface = token("--surface");
  probe.remove();
  if (![accent, soft, onAccent, primary, surface].every(Boolean)) return;
  const zebra = shadow.querySelector(".list-row.is-zebra");
  const backgrounds = [surface, zebra && rgb(getComputedStyle(zebra).backgroundColor)].filter(Boolean);
  const standsOut = (fill) => backgrounds.every((bg) => contrast(fill, bg) >= 1.1);
  const mode = standsOut(soft) && contrast(accent, soft) >= 4.5 ? ""
    : standsOut(soft) && contrast(primary, soft) >= 4.5 ? "text"
    : standsOut(accent) && contrast(onAccent, accent) >= 4.5 ? "solid"
    : "invert";
  if (mode) w.dataset.kkChips = mode;
}

// Tags: keep only the chips that fit on their one line, then "+N" for the rest, so no tag is
// ever cut mid-word. Only the first chip may shrink (with "…"), when even it can't fit.
function fitTags(shadow, t, locale) {
  if (typeof shadow.querySelectorAll !== "function") return;
  const fmt = new Intl.NumberFormat(locale);
  for (const box of shadow.querySelectorAll(".kk-tags")) {
    const more = box.querySelector(".kk-more");
    const chips = box.querySelectorAll(".kk-tag");
    const overflows = () => box.scrollWidth > box.clientWidth + 1;
    if (overflows()) {
      more.hidden = false;
      for (let i = chips.length - 1, hidden = 1; i > 0; i--, hidden++) {
        chips[i].remove();
        more.textContent = t("tags_more", "+{n}").replace("{n}", () => fmt.format(hidden));
        if (!overflows()) break;
      }
    }
    if (more.hidden) more.remove();
    box.classList.add("is-fitted");
  }
}

// Drop trailing rows until the list fits the cell (the shell clips but never trims).
function fitRows(shadow) {
  const body = shadow.querySelector(".list-body");
  if (!body) return;
  const rows = body.querySelectorAll(".list-row");
  for (let i = rows.length - 1; i > 0 && body.scrollHeight > body.clientHeight + 1; i--) rows[i].remove();
}

export default async function render(shadow, ctx) {
  const t = typeof ctx?.t === "function" ? ctx.t : (_key, fallback) => fallback;
  const locale = ctx?.locale || "en";
  const size = ["xs", "sm", "md", "lg"].includes(ctx?.cell?.size) ? ctx.cell.size : "md";
  const data = ctx?.data ?? {};
  // Layout tweaks, colours from theme tokens only: each row is one column (plus the thumbnail), with the
  // domain · age line last, under the excerpt, summary and tags. fitRows() trims rows that don't fit.
  const css = `<link rel="stylesheet" href="/static/style/spectra-widgets.css">
    <style>
      /* No bold anywhere: the theme's regular weight for every text (.w.w beats .w-title h3). */
      .w.w, .w.w * { font-weight: var(--fw-regular); }
      .list-row { grid-template-columns: minmax(0, 1fr); align-items: start; }
      .list-row.has-thumb { grid-template-columns: auto minmax(0, 1fr); }
      /* One column of lines per Bookmark, spaced so title, excerpt, summary, tags and site · age read
         as separate lines; hierarchy from size and weight first, colour second (paper and the
         ink-* themes give all three text tokens the same colour). */
      .kk-main { min-width: 0; display: flex; flex-direction: column; gap: 0.2em; }
      .list-lead { align-items: flex-start; }
      .list-lead .ph-bold, .kk-favicon { flex: none; margin-top: 0.15em; }
      /* Title: up to two lines, a step heavier than the rest; larger in full-panel cells. */
      .w.w .list-title { font-weight: var(--fw-medium); white-space: normal; line-height: 1.15;
        display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
      .size-lg .list-title { font-size: var(--fs-lead); }
      .kk-summary, .kk-excerpt { margin: 0; font-size: var(--fs-label); line-height: 1.3; color: var(--text-secondary);
        display: -webkit-box; -webkit-box-orient: vertical; overflow: hidden; }
      .kk-summary { -webkit-line-clamp: 2; line-clamp: 2; }
      /* First lines of the Bookmark itself: 1, 2 or 3 lines, preserving its own line breaks. */
      .kk-excerpt { white-space: pre-line; overflow-wrap: anywhere; }
      .kk-excerpt.kk-lines-1 { -webkit-line-clamp: 1; line-clamp: 1; }
      .kk-excerpt.kk-lines-2 { -webkit-line-clamp: 2; line-clamp: 2; }
      .kk-excerpt.kk-lines-3 { -webkit-line-clamp: 3; line-clamp: 3; }
      /* Tags: filled chips (no borders, they vanish when dithered) in the tags accent. */
      .kk-tags { display: flex; gap: var(--space-1); font-size: var(--fs-label); overflow: hidden; }
      .kk-tag, .kk-more { flex: none; white-space: nowrap; line-height: 1.35; }
      .kk-tag { padding: 0 0.45em; background: var(--accent-6-soft); color: var(--accent-6);
        border-radius: var(--pill-radius, 0); }
      .kk-more { color: var(--text-secondary); }
      /* Fallback pairings, chosen by pickChips() from the theme's measured contrast. */
      .w[data-kk-chips="text"] .kk-tag { color: var(--text-primary); }
      .w[data-kk-chips="solid"] .kk-tag { background: var(--accent-6); color: var(--on-accent); }
      .w[data-kk-chips="invert"] .kk-tag { background: var(--text-primary); color: var(--surface); }
      .kk-tags.is-fitted .kk-tag:first-child { flex-shrink: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
      /* Site · age: the quietest line. */
      .list-meta { display: block; min-width: 0; overflow: hidden; text-overflow: ellipsis;
        font-size: var(--fs-caption); line-height: 1.25; color: var(--text-muted); }
      .kk-thumb { width: 4.5em; height: 3em; object-fit: cover; border-radius: 0.25em; }
      .kk-favicon { width: 1em; height: 1em; object-fit: contain; }
      .kk-caption { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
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
  const icon = Object.hasOwn(SOURCE_ICONS, data.source) ? SOURCE_ICONS[data.source] : "bookmarks-simple";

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
  const excerptLines = [1, 2, 3].includes(Number(data.excerpt_lines)) ? Number(data.excerpt_lines) : 0;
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
    const excerpt = excerptLines ? String(it.excerpt ?? "").trim() : "";
    const summary = size === "lg" ? String(it.summary ?? "").trim() : ""; // full-panel cells only
    const icon = favicon
      ? `<img class="kk-favicon" src="${esc(favicon)}" alt="">`
      : `<i class="ph-bold ph-${esc(Object.hasOwn(TYPE_ICONS, it.type) ? TYPE_ICONS[it.type] : "bookmark-simple")}" aria-hidden="true"></i>`;
    const lead = `
        <div class="list-lead">
          ${icon}
          <span class="list-title">${esc(demo[it.id] ?? it.title)}</span>
        </div>`;
    // Title, then the Bookmark's own first lines, then summary, then tags, then the domain · age line.
    const extra = (excerpt ? `<p class="kk-excerpt kk-lines-${excerptLines}">${esc(excerpt)}</p>` : "")
      + (summary ? `<p class="kk-summary">${esc(summary)}</p>` : "")
      + (tags.length
        ? `<div class="kk-tags">${tags.map((x) => `<span class="kk-tag">${esc(x)}</span>`).join("")}`
          + `<span class="kk-more" hidden></span></div>`
        : "")
      + (meta ? `<span class="list-meta">${meta}</span>` : "");
    return `
      <div class="list-row${thumb ? " has-thumb" : ""}${i % 2 ? " is-zebra" : ""}">
        ${thumb ? `<img class="kk-thumb" src="${esc(thumb)}" alt="">` : ""}
        <div class="kk-main">${lead}${extra}</div>
      </div>`;
  }).join("");

  shadow.innerHTML = shell(icon, header(data, t),
    rows
      ? `<div class="w-body list-body">${rows}</div>`
      : `<div class="w-body"><p class="u-muted">${esc(t("empty", "Nothing here yet."))}</p></div>`,
    meta);
  // Measure the final layout: Tesserae's widget stylesheet (a <link> in the shadow root, so it
  // loads after innerHTML) and the theme's font must be in, or the fit is done on the wrong
  // sizes. composer.js awaits render(), so the screenshot waits for this.
  const link = typeof shadow.querySelector === "function" ? shadow.querySelector('link[rel="stylesheet"]') : null;
  if (link && !link.sheet) await new Promise((done) => { link.onload = link.onerror = done; });
  const fonts = typeof document !== "undefined" ? document.fonts?.ready : null;
  if (fonts) await fonts;
  pickChips(shadow);
  fitTags(shadow, t, locale);
  fitRows(shadow);
}
