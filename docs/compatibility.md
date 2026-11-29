# Karakeep compatibility floor

> **Tested with Karakeep v0.35.0 (2026-11-15). Compatible from v0.32.0 (2026-05-08).**

The floor is the oldest tagged Karakeep release that has everything the Widget Family calls. It was
found by reading Karakeep's source at every server release tag (v0.19.0 → v0.35.0: OpenAPI spec,
REST route files, search-query parser, shared types, API-key scope list) and checking each
endpoint, query parameter, response field and search qualifier the plugins use. The conclusions are
for tagged releases, derived from source: no live v0.32.0 server was run.

## What breaks just below the floor

v0.31.0 (2026-02-22) is the last release without the Feed list and without API-key scopes:

- **`GET /api/v1/feeds` does not exist** (404). `packages/api/routes/feeds.ts` first appears in commit
  `25ff6a79` "feat(api): expose feed subscriptions via REST API (#2635)", first contained in tag
  v0.32.0. The OpenAPI spec at v0.31.0 has no `/feeds` path; v0.32.0 adds `/feeds`,
  `/feeds/{feedId}` and `/feeds/{feedId}/fetch`. The Feed dropdown (`karakeep_core.choices("feeds")`)
  and the Feed Source (`karakeep_bookmarks`, which resolves a Feed id to its name through
  `GET /feeds`) both need it.
- **API-key scopes do not exist** (commit `d95e6f8f` "feat: add granular API key scopes (#2731)" →
  v0.32.0). There is no `feeds:read` to grant; every key is full access. The widgets still work with
  such a key on a server between the two, but the README's scope advice applies only from v0.32.0.

Everything else the widgets use is present on v0.31.0. If the Feed dropdown were replaced by a
free-text Feed name, the floor would drop to v0.31.0 (`source:rss` for "All feeds" needs v0.31.0,
commit `b05a7531`); the spec (story 17) asks for the dropdown, so the floor is v0.32.0.

On a server below v0.32.0 the Feed dropdown shows a note row ("Couldn't load feeds from …") instead
of failing, and the Search Query Source keeps working (`feed:"Name"` has existed since v0.24.0).

## What the plugins call, and since when

Re-verified against `karakeep_core/server.py` and `karakeep_bookmarks/server.py` on
`feat/karakeep-widget-family` (ef16d0f). "Since" is the first release containing it, continuously.

| Widget call | Since | Where |
|---|---|---|
| `GET /bookmarks` with `archived`, `favourited`, `sortOrder`, `limit`, `cursor`, `includeContent` | `includeContent` default flipped true→false in v0.30.0; the widget always sends `includeContent=false` explicitly | `fetch_filtered`, `Filters.push_into` |
| `GET /bookmarks/search` with `q`, `limit`, `cursor`, `sortOrder`, `includeContent` | search REST ≥ v0.21.0; `sortOrder` ≥ v0.25.0 | Search Query and Feed Sources |
| `GET /lists`, `GET /lists/{id}`, `GET /lists/{id}/bookmarks` | before v0.30.0 | List Source, List dropdown |
| `GET /tags` (no query), `GET /tags/{id}`, `GET /tags/{id}/bookmarks` | before v0.30.0 | Tag Source, Tag dropdown |
| **`GET /feeds`** | **v0.32.0** | Feed dropdown, Feed Source |
| `GET /assets/{id}` (thumbnails, optional) | v0.25.0 | `_download_asset` |
| Bookmark fields `id createdAt title archived favourited tags summary source content.*` | `source` ≥ v0.25.0 (not read by the widgets) | `_row`, `_with_extras` |
| Search qualifiers `is:link is:text is:media -is:archived`, `or`, parentheses | `is:link/text/media` ≥ v0.22.0 | pushed filters |
| `age:<1d` / `age:<7d` / `age:<30d` (never negated) | v0.24.0 (`95f504c0`) | Since filter |
| `feed:"Name"` | v0.24.0 (`af6774fa`) | Feed Source |
| `source:rss` (All feeds) | **v0.31.0** (`b05a7531`) | Feed Source, "All feeds" |
| API-key scopes `bookmarks:read lists:read tags:read feeds:read assets:read` | **v0.32.0** | README |

Boundary facts re-checked by hand for this ticket at v0.30.0, v0.31.0, v0.32.0 and v0.35.0:
`GET /lists/{listId}` and `GET /tags/{tagId}` exist in `packages/api/routes/{lists,tags}.ts` at all
four; the search parser has `is:fav|archived|link|text|media`, `feed:`, `age:` (value `<`/`>` +
number + `d|w|m|y`) and `or`/parentheses/`-` at all four; `source:` is missing at v0.30.0 and present
from v0.31.0; `GET /feeds` and the `feeds` scope resource are missing at v0.31.0 and present from
v0.32.0.

## Per-release matrix (the rows that decide the floor)

| Release | Date | `GET /feeds` | Key scopes | `source:` | `age:` | `feed:` | `is:media` |
|---|---|---|---|---|---|---|---|
| v0.35.0 | 2026-11-15 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| v0.33.1 – v0.34.1 | 2026-08-01 … 10-22 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **v0.32.0** | **2026-05-08** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| v0.31.0 | 2026-02-22 | **✗** | **✗** | ✓ | ✓ | ✓ | ✓ |
| v0.30.0 | 2026-01-01 | ✗ | ✗ | **✗** | ✓ | ✓ | ✓ |
| v0.24.0 – v0.29.x | 2025-04 … 12 | ✗ | ✗ | ✗ | ✓ | ✓ | ✓ |
| v0.22.0 – v0.23.2 | 2025-02 … 04 | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ |
| v0.21.0 | 2025-01-05 | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| v0.19.0 – v0.20.0 | 2024-11 … 12 | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ (no search REST either) |

The full machine-computed matrix, with every other check (parameters, fields, route files), is
produced by the `fetchfiles.py` / `analyze.py` scripts described in the implementation notes. Across
v0.30.0 → v0.35.0 **nothing the widgets use was removed or renamed**, so a client coded to v0.35 and
tolerant of absent optional fields works on every release from v0.32.0.

Reproducing a boundary check (blobless clone, no checkout):

```sh
git clone --filter=blob:none --no-checkout https://github.com/karakeep-app/karakeep.git repo
git -C repo ls-tree -r --name-only v0.31.0 packages/api/routes   # no feeds.ts
git -C repo ls-tree -r --name-only v0.32.0 packages/api/routes   # feeds.ts
git -C repo show v0.32.0:packages/shared/types/apiKeys.ts        # scopes incl. "feeds"
git -C repo show v0.31.0:packages/shared/types/apiKeys.ts        # fails: no scopes yet
git -C repo show v0.32.0:packages/shared/searchQueryParser.ts    # "age:", "source:", "feed:"
```

## Behaviour differences inside the supported range (v0.32.0 – v0.35.0)

| Change | Affects | How the widget copes |
|---|---|---|
| The search lexer treats any word starting with `and` / `or` (`android`, `order`) as an operator, and everything after it degrades to plain text (#3301, fixed in v0.35.0) | v0.32 – v0.34 | Qualifiers the widget pushes go **before** the Search Query; Types, Since and Include archived are always re-applied locally |
| `-age:<…>` negation ignored (#3254, fixed in v0.35.0) | v0.32 – v0.34 | The widget never negates `age:` |
| `before:` not inclusive of the whole day (#3255, fixed in v0.35.0) | v0.32 – v0.34 | The widget never uses `before:` |
| `searchMode`, `signed-url`, `embeddingStatus`, `firstCreatedAt` appear in v0.33.1 | v0.32.x lacks them | Not used |

## Independent of version

- The Feed and Search Query Sources need search (**Meilisearch**) on the Karakeep server
  (`MEILI_ADDR`). Without it Karakeep answers `/bookmarks/search` with a masked HTTP 500, which the
  widget reports as "Search isn't available on this Karakeep".
- v0.33.0 has no git tag (only v0.33.1 and v0.33.2 are tagged); irrelevant for the floor.
- Karakeep's `main` branch at the time of writing (63 commits after v0.35.0) has a byte-identical
  OpenAPI spec, search parser and REST routes for everything above.

## When to re-check

Re-run the boundary checks when the widgets start using a new endpoint, parameter, field or search
qualifier, and bump the "Tested with" version in `README.md` when a newer Karakeep release has been
tried.
