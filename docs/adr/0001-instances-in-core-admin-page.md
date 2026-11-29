---
status: accepted
---

# Karakeep Instances live in a `karakeep_core` admin page, not in plugin settings

Users must be able to configure several Karakeep Instances (each a name, base URL and API Key — e.g. a self-hosted home server and a cloud account), and each bookmarks cell picks exactly one. Tesserae's plugin-wide `settings` are a flat, fixed list of fields and cannot hold a repeatable list, so we follow the `calendar_core` precedent: a `karakeep_core` data plugin owns an admin page (`/plugins/karakeep_core/`) where Instances are added, tested and removed, stores them in a JSON file in its own `data_dir`, and exposes them to widgets via `choices()` (for the cell's Instance dropdown) and the plugin registry (at render time). Cells reference an Instance by an internal id, so renaming is safe and deleting yields an explicit error card rather than a silent fallback.

## Considered Options

- **Plugin `settings` with `secret: true`** — masked API key in `settings.json`, but only one Instance (or a fixed number of numbered slots, which is clumsy and caps the count).
- **Per-cell URL + secret API key options** — repeatable, but users re-enter credentials in every cell and changing a key means editing every cell.

## Consequences

- API Keys are stored in plain JSON in `karakeep_core`'s `data_dir` instead of Tesserae's `<name>_secret` settings mechanism; the admin page must never echo a saved key back to the browser (write-only field, "leave blank to keep").
- The catalog entry must list both folders (`karakeep_core`, `karakeep_bookmarks`) in `folders`, and future widgets (`karakeep_feeds`, `karakeep_stats`) reuse the same Instances.
- Cell dropdowns for Lists/Tags/Feeds depend on the chosen Instance and only refresh after save-and-reopen (Tesserae limitation).
