// Sample payloads for the prototype: the same shape karakeep_bookmarks/server.py fetch()
// returns (see its module docstring), built from hand-written Bookmarks so every case shows
// up: long titles, many tags, long domains, every Bookmark Type, summaries, images.

export type Options = {
  source: string; // all | favourites | list | tag | feed | search
  display: string; // list | count
  state: string; // ok | stale | demo | empty | error
  items: number;
  show_tags: boolean;
  show_summary: boolean;
  show_favicon: boolean;
  show_thumbnails: boolean;
  title: string;
};

const HOUR = 3600_000;
const DAY = 24 * HOUR;

type Sample = {
  title: string;
  domain: string;
  type: "link" | "note" | "image" | "pdf";
  age: number; // ms before now
  tags: string[];
  summary: string;
  hue: number; // favicon / thumbnail colour
};

const SAMPLES: Sample[] = [
  { title: "Designing calm interfaces for e-ink displays", domain: "blog.example.org", type: "link", age: 25 * 60_000,
    tags: ["e-ink", "design", "to read"], summary: "Why low refresh rates and limited palettes call for bigger type, fewer greys and generous spacing.", hue: 200 },
  { title: "Rust 2026 edition: what changes for async code", domain: "rust-lang.example", type: "link", age: 3 * HOUR,
    tags: ["rust", "async", "programming", "release notes", "later"], summary: "A tour of the edition's async closures, trait upcasting and the new lints.", hue: 20 },
  { title: "Groceries for the weekend", domain: "", type: "note", age: 5 * HOUR,
    tags: ["home"], summary: "", hue: 120 },
  { title: "Self-hosting your bookmarks with Karakeep, Meilisearch and a Raspberry Pi in the cupboard", domain: "selfhosted.example.com", type: "link", age: 20 * HOUR,
    tags: ["self-hosting", "karakeep", "raspberry-pi", "meilisearch", "homelab", "docker", "backup"], summary: "Step-by-step setup with Docker Compose, nightly backups and search that survives restarts.", hue: 280 },
  { title: "Whiteboard from Tuesday's planning", domain: "", type: "image", age: 2 * DAY,
    tags: ["work", "planning"], summary: "", hue: 50 },
  { title: "Annual report 2025 (PDF)", domain: "", type: "pdf", age: 3 * DAY,
    tags: ["finance"], summary: "Revenue grew 12% while operating costs stayed flat; the outlook section covers hiring plans.", hue: 0 },
  { title: "A very-long-domain example that stresses the meta line", domain: "documentation.subdomain.very-long-company-name.example.co.uk", type: "link", age: 6 * DAY,
    tags: [], summary: "", hue: 160 },
  { title: "Sourdough starter, day by day", domain: "kitchen.example", type: "link", age: 9 * DAY,
    tags: ["cooking", "bread"], summary: "Feeding schedule, hydration ratios and how to tell when it's ready to bake with.", hue: 35 },
  { title: "Untitled", domain: "news.example.net", type: "link", age: 14 * DAY,
    tags: ["news"], summary: "", hue: 220 },
  { title: "Keyboard layouts compared: QWERTY, Colemak-DH and Workman for programmers", domain: "keyboards.example", type: "link", age: 30 * DAY,
    tags: ["keyboards", "ergonomics"], summary: "Finger travel, same-finger bigrams and how long the switch really takes.", hue: 300 },
  { title: "Meeting notes: Q3 retro", domain: "", type: "note", age: 45 * DAY,
    tags: ["work", "retro", "team"], summary: "Shipped on time; on-call load is the top pain point.", hue: 90 },
  { title: "Mountain trail map", domain: "", type: "image", age: 90 * DAY,
    tags: ["travel", "hiking"], summary: "", hue: 140 },
];

const SOURCE_NAMES: Record<string, string> = {
  list: "Reading / Weekend", tag: "self-hosting", feed: "Hacker News", search: "#rust is:fav",
};

// Small inline images: server.py only ever sends data: URIs (client.js ignores anything else).
const svg = (body: string, w: number, h: number) =>
  "data:image/svg+xml;base64," + Buffer.from(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${body}</svg>`,
  ).toString("base64");
const favicon = (hue: number, letter: string) =>
  svg(`<rect width="32" height="32" rx="6" fill="hsl(${hue} 60% 45%)"/><text x="16" y="22" font-family="sans-serif" font-size="18" font-weight="700" text-anchor="middle" fill="#fff">${letter}</text>`, 32, 32);
const thumbnail = (hue: number) =>
  svg(`<rect width="160" height="100" fill="hsl(${hue} 45% 70%)"/><circle cx="120" cy="30" r="16" fill="hsl(${hue} 60% 88%)"/><path d="M0 100 L55 45 L95 80 L120 60 L160 100Z" fill="hsl(${hue} 50% 40%)"/>`, 160, 100);

export function buildPayload(o: Options): Record<string, unknown> {
  const header = {
    display: o.display === "count" ? "count" : "list",
    source: o.source,
    source_name: SOURCE_NAMES[o.source] ?? "",
    title: o.title.trim(),
  };
  if (o.state === "error") {
    return { error: "API key rejected", error_code: "unauthorized" };
  }
  const extra: Record<string, unknown> = {};
  if (o.state === "stale") extra.stale = { age_s: 2 * 3600 + 300, error_code: "unreachable" };
  if (o.state === "demo") Object.assign(extra, { demo: true, instance: "" });

  if (header.display === "count") {
    return { ...header, ...extra, count: o.state === "empty" ? 0 : 1234, capped: o.state !== "empty" };
  }
  const n = o.state === "empty" ? 0 : Math.max(0, Math.min(o.items, SAMPLES.length));
  const now = Date.now();
  const items = SAMPLES.slice(0, n).map((s, i) => {
    const row: Record<string, unknown> = {
      id: o.state === "demo" && i < 3 ? `demo-${i + 1}` : `bm-${i + 1}`,
      title: s.title,
      domain: s.domain,
      type: s.type,
      created_at: new Date(now - s.age).toISOString(),
    };
    // Like server.py: a key is present only when its toggle is on.
    if (o.show_tags) row.tags = s.tags;
    if (o.show_summary) row.summary = s.summary;
    if (o.show_favicon) row.favicon = s.type === "link" ? favicon(s.hue, s.domain[0]?.toUpperCase() ?? "?") : "";
    if (o.show_thumbnails) row.thumbnail = s.type === "link" || s.type === "image" ? thumbnail(s.hue) : "";
    return row;
  });
  return { ...header, ...extra, items };
}
