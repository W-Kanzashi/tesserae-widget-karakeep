<img src="assets/icon.svg" width="64" height="64" alt="">

# tesserae-karakeep-widget

Created in [T3 Code](https://t3.codes).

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
  of `count_capped` is a string.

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
