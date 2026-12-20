<img src="assets/icon.png" width="64" height="64" alt="">

# tesserae-widget-karakeep

Your [Karakeep](https://karakeep.app) Bookmarks on a [Tesserae](https://github.com/dmellok/tesserae) e-ink dashboard: the newest ones as a list, or how many there are as a count. Display only: nothing is ever written back to Karakeep.

> **Tested with Karakeep v0.35.0. Compatible from v0.32.0.** See [Compatibility](#compatibility).

## What's in the Widget Family

The Widget Family is published as one bundle of two plugins that share the same Karakeep Instances:

| Plugin | Kind | What it does |
|---|---|---|
| **Karakeep Core** (`karakeep_core`) | data | Holds your Karakeep Instances (name, URL, API Key) on an admin page: **Plugins → Karakeep Core**. No widget of its own. |
| **Karakeep, Bookmarks** (`karakeep_bookmarks`) | widget (xs, sm, md, lg) | Shows the newest Bookmarks of a Source, or a Count of them. |

Self-hosted (local network) and cloud Karakeep Instances behave identically. You can add several and pick one per cell.

## Install

1. In Tesserae open **Widgets → Browse catalog**, find **Karakeep** and install it. Both plugins install together (all or nothing).
2. Open **Plugins → Karakeep Core** and add an Instance (next section).
3. Add a **Karakeep, Bookmarks** cell to a dashboard. Until an Instance exists the cell shows demo Bookmarks, so you can see the layout first.

Requires Tesserae 0.514.0 or newer for full behaviour (see [Tesserae version notes](#tesserae-version-notes)).

## Add a Karakeep Instance

### 1. Create a read-only API Key in Karakeep

In Karakeep open **Settings → API keys → New API key**, name it (for example `Tesserae`), choose **Limited scopes** and set exactly these resources to **Read**:

| Scope | Needed for |
|---|---|
| `bookmarks:read` | every Source, and the Test connection button |
| `lists:read` | the List Source and the List dropdown |
| `tags:read` | the Tag Source and the Tag dropdown |
| `feeds:read` | the Feed Source and the Feed dropdown |
| `assets:read` (shown as **Attachments**) | thumbnails stored by Karakeep; optional, skip it if you never turn on Show thumbnails |

Leave everything else on **None**; the widgets never write. Copy the key when Karakeep shows it (it is shown once).

A key missing a scope doesn't break the cell: the matching Source reports "API key lacks a required scope" and the rest keep working. Karakeep older than v0.32 has no scopes at all (every key is full access).

### 2. Add it in Tesserae

Open **Plugins → Karakeep Core**, find **Add Instance** and fill in:

| Field | Value |
|---|---|
| **Name** | Anything you like, e.g. `Home` or `Cloud`. Shown in cells and the Instance dropdown; renaming it later is safe. |
| **Base URL** | Self-hosted on your network: `http://192.168.1.20:3000` (your server's address and port). Cloud: `https://cloud.karakeep.com`. A trailing `/` or `/api/v1` is removed for you. |
| **API Key** | The key from step 1. It is write-only: it is never shown again, and leaving the field blank on an existing Instance keeps the stored key. |

Press **Test connection**: it makes one small read (`GET /api/v1/bookmarks?limit=1`) and tells you whether the URL is reachable, the key is accepted and a scope is missing.

Tesserae's own server must be able to reach the Karakeep URL (the panel itself never talks to Karakeep). API Keys are stored as plain JSON in Karakeep Core's data folder, not in Tesserae's secret settings, so use a read-only key as above.

## Cell options

Each **Karakeep, Bookmarks** cell has these options. The first few are always visible; the rest sit under **More options**.

| Option | Default | What it does |
|---|---|---|
| **Instance** | first Instance | Which Karakeep Instance this cell shows. A deleted Instance shows an error card instead of silently using another. |
| **Source** | All | Which Bookmarks to show; see [Sources](#sources). |
| **List** / **Tag** / **Feed** / **Search Query** | none | The detail for the chosen Source (only the one that applies is shown). |
| **Display** | List | **List** shows the newest Bookmarks; **Count** shows how many there are, see [Count](#count). Extra-small cells always show Count. |
| **Types** | all | Show only some Bookmark Types: Link, Note, Image, PDF. None picked = every type. |
| **Max items** | 20 | The most Bookmarks listed (1–100); smaller cells show fewer. |
| *More options* | | |
| **Since** | Any time | Hide Bookmarks saved before the last 24 hours, 7 days or 30 days. |
| **Include archived** | off | Also show Bookmarks you archived in Karakeep. |
| **Title** | Source's name | Header text. |
| **Show tags** | off | Each row lists the Bookmark's tags. |
| **Show summary** | off | Large cells show each Bookmark's AI summary from Karakeep, when it has one. |
| **Show first lines** | Off | List cells show the first 1, 2 or 3 lines of each Bookmark's own text (note text, page text or link description), not Karakeep's AI summary. |
| **Show favicon** | off | Each link shows its site icon. |
| **Show thumbnails** | off | Medium and large cells show each link's preview image: the one Karakeep stored (needs `assets:read`), else the page's own. |
| **Refresh** | With dashboard | How often Karakeep is asked; see [Refresh and stale data](#refresh-and-stale-data). |

Favicons and thumbnails need Pillow on the Tesserae host; without it they are quietly left out and everything else works. A page's own preview image (when Karakeep stored none) is downloaded by Tesserae from that site directly; your API Key is never sent anywhere except your own Karakeep Instance. Because a bookmarked page chooses its own favicon and preview image addresses, those downloads go through Tesserae's network guard: addresses on the Tesserae host itself, your local network or a cloud metadata service are refused (also after a redirect) and the image is simply left out. Images stored by Karakeep still load from an Instance on your local network. Images over 1 MiB or 16 megapixels are left out; downscaled copies are cached in the widget's data folder under `images/`.

The List, Tag and Feed dropdowns are filled from the selected Instance and only refresh after you **save and reopen** the cell (a Tesserae limitation), so after changing the Instance save first, then reopen.

## Sources

| Source | Shows | Needs |
|---|---|---|
| **All** | Every Bookmark, newest first. | |
| **Favourites** | Bookmarks you starred. | |
| **List** | One Karakeep List (nested Lists are labelled "Parent / Child"). | `lists:read` |
| **Tag** | Bookmarks with one tag. | `tags:read` |
| **Feed** | One Feed's Bookmarks (Feed Bookmarks), or **All feeds**. | `feeds:read`, Meilisearch, Karakeep ≥ 0.32 |
| **Search Query** | Anything Karakeep's [search query language](https://docs.karakeep.app/using-karakeep/search-query-language) can express, e.g. `#rust is:fav` or `list:"Reading" -is:archived`. | Meilisearch |

Notes:

- **Search needs Meilisearch.** The Feed and Search Query Sources use Karakeep's search, which requires search (Meilisearch) to be configured on the Karakeep server (`MEILI_ADDR`). Without it Karakeep fails every search, and the cell says "Search isn't available on this Karakeep".
- The Search Query is sent as typed. Types, Since and Include archived are added in front of it and re-checked in Tesserae, so they also work on Karakeep v0.32–0.34, where words starting with `and` or `or` (such as `android`) confuse Karakeep's search parser (fixed in v0.35).
- A Feed is stored by id, so renaming it in Karakeep keeps the cell working; a Feed whose name contains a double quote can't be searched (rename it in Karakeep).
- A List or Tag that was deleted shows "no longer exists. Pick another one in this cell's options".
- Archived Bookmarks are hidden unless **Include archived** is on.

## Count

With **Display** set to **Count** (and always in extra-small cells) the cell shows a number instead of a list. Karakeep has no per-Source totals, so the widget pages through the Source with all the cell's filters applied and counts the matches. A number with a plus, such as **500+**, means "at least this many". It appears when:

- **More than 500 Bookmarks** matched: the count is capped at 500.
- **The 500-Bookmark scan cap** stopped the scan: Types, Since, Include archived (and the Image/PDF split) are checked in Tesserae for Lists, Tags, All and Favourites, so at most 500 Bookmarks are looked at and fewer than 500 may match even though more exist further back, e.g. `230+`.
- **The time budget ran out:** Tesserae allows about 12 seconds to prepare a whole dashboard page, so each request gets 4 seconds and a cell stops paging after about 8 seconds in total. A slow Karakeep over a slow link can end a scan early with `N+`.

A count without a plus is exact.

## Refresh and stale data

- **Refresh** = **With dashboard** (the default) asks Karakeep on every dashboard refresh. **5, 15 or 60 minutes** reuse the last result until that time has passed (unless Tesserae asks for fresh data).
- The last good result of every cell is always kept. If Karakeep can't be reached, rejects the key, lacks a scope or errors, the cell keeps showing that result with a small **stale** marker and its age, instead of going blank.
- Configuration problems are never hidden behind old data: a removed Instance, a missing List/Tag/Feed or an unset Search Query show their own message. Before the first successful fetch an error is shown as a card.

## Compatibility

**Tested with Karakeep v0.35.0; compatible from v0.32.0.**

v0.32.0 is the oldest release that has `GET /api/v1/feeds` (the Feed dropdown and Feed Source) and API-key scopes. Below it:

- On v0.31.x the widgets work except for Feeds: the Feed dropdown shows a note instead of the list, and a Feed cell that names a Feed shows "Not found on Karakeep". Use the **Search Query** Source with `feed:"Name"` or `source:rss` (needs v0.31) in the meantime.
- Below v0.24 the `age:` and `feed:` search qualifiers (used by Since and the Feed Source) are missing; those releases aren't supported.

### Tesserae version notes

- The widget's dropdowns follow the cell's selected Instance (List, Tag and Feed lists) from **Tesserae 0.514.0**, which passes the cell's saved options to dropdown providers. On an older Tesserae they always list the first Instance's data, so use Tesserae 0.514.0 or newer if you have more than one Instance.
- Favicons and a page's own preview image are only downloaded through Tesserae's network guard (`app.net_guard.fetch_bytes`, in Tesserae since 0.172.0). On an older Tesserae they are left out rather than fetched unguarded; thumbnails stored by Karakeep still work.

## Troubleshooting

| What you see | Meaning |
|---|---|
| "Can't reach Karakeep" | Tesserae's server can't open the Base URL: check the address/port, that Karakeep is up, and firewalls/TLS. |
| "API key rejected" | Karakeep answered 401: paste a valid API Key in Karakeep Core. |
| "API key lacks a required scope" | Add the scope listed above to the key (or create a new key with all of them). |
| "Search isn't available on this Karakeep" | Feed and Search Query Sources need Meilisearch on the Karakeep server. |
| Demo Bookmarks with "not configured" | No Instance exists yet: add one under Plugins → Karakeep Core. |

## Translations

The **Karakeep, Bookmarks** widget (`karakeep_bookmarks`) is translatable. Adding a language
needs no code change — just two edits:

1. **Copy** `karakeep_bookmarks/strings/en.json` to `karakeep_bookmarks/strings/<tag>.json`,
   where `<tag>` is a language tag like `fr`, `de` or `pt-BR` (lowercase language, optional
   uppercase region). Translate the values; keep the keys. The file stays flat
   (`"key": "text"`, no nesting).
2. **Declare** the tag in `karakeep_bookmarks/plugin.json` by appending it to `"locales"`
   (`"en"` stays first), e.g. `"locales": ["en", "fr"]`.

Rules (checked by `tests/test_i18n_contract.py`, same as Tesserae's own widget contract):

- Every key **without** a dot (panel text, error messages, demo titles) must be present
  and non-blank. Keep placeholders such as `{n}` and `{name}` as they are.
- `cell_options.<option>.label|help|placeholder` keys (the cell editor) are optional; a
  missing one falls back to English.
- Plural or case variants may be added as `<key>_zero|_one|_two|_few|_many|_other`
  (or `_genitive`, `_accusative`); no other extra keys.
- Don't translate relative ages ("3h ago") or numbers ("1,234", "500+"): `client.js`
  formats them with `Intl` in the panel's locale (`ctx.locale`). Only the `{n}+` pattern
  of `count_capped` and the `+{n}` of `tags_more` (tags that didn't fit) are strings.

Check your file, then preview it:

```sh
python -m pytest -q tests/test_i18n_contract.py
python tools/validate_manifest.py
# with a Tesserae dev host: /_test/render?plugin=karakeep_bookmarks&size=md&locale=<tag>
```

Known limits (Tesserae, not this widget):

- `karakeep_core` is a `data` plugin, and Tesserae's manifest schema doesn't allow
  `locales` on data plugins, so its **admin page (Instances) is English only**.
- Option **choice labels** (e.g. Source: All, Favourites, …; Since: Last 24 hours, …) and
  dropdown rows filled from Karakeep (Instances, Lists, Tags, Feeds) can't be translated by
  Tesserae's strings mechanism. List, Tag and Feed names are shown as you named them in Karakeep.
- Errors made by Tesserae itself (timeouts, denied capabilities) are shown in English.

## Development and testing

The tests run offline against a fake Tesserae host and a fake Karakeep server. See [tests/README.md](tests/README.md) for the harness; in short:

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python tools/validate_manifest.py
```

Plugin code uses only the Python standard library and Tesserae's host helpers (`flask`, `app.net_guard`; Pillow is optional, for favicons and thumbnails) and never reads environment variables.

## Licence

[AGPL-3.0](LICENSE). This project is not affiliated with Karakeep or Tesserae.
