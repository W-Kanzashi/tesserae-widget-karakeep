# Future: `karakeep_feeds` widget (Feed status board)

Status: not started — deferred from v1 (grilling session, 2026-11-29).

## Idea

A widget about the **Feeds** themselves (not their Feed Bookmarks): a glanceable health board
of the RSS/Atom subscriptions configured in the Karakeep Instance.

Example rows:

- `Hacker News   ✓  12 min ago`
- `Some blog     ✗  failing since 2 days`

## Known facts

- `GET /api/v1/feeds` returns `{id, name, url, enabled, importTags, lastFetchedStatus,
  lastFetchedAt, lastSuccessfulFetchAt}` per Feed (in the OpenAPI spec, missing from the docs site).
- Needs an API key scope that can read feeds (check exact scope name in
  `packages/shared/types/apiKeys.ts`).
- Belongs to the Widget Family: reuses `karakeep_core` Instance URL + API Key.

## Open questions

- Show disabled Feeds? Sort by name, by status (failing first), or by last fetch?
- Show per-Feed count of new Feed Bookmarks since last render?
