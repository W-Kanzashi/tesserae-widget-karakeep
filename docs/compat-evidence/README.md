# Compatibility evidence

Scripts and output behind [`../compatibility.md`](../compatibility.md).

```sh
git clone --filter=blob:none --no-checkout https://github.com/karakeep-app/karakeep.git repo
git -C repo tag | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V > tags.txt
python3 fetchfiles.py   # per tag: the OpenAPI spec, search parser, shared types, REST routes -> dump/
python3 analyze.py      # per-tag feature checks -> rows.json, prints earliest-continuous-from per check
```

Run both from a scratch directory holding `repo/` and `tags.txt` (they read those from the working
directory). `matrix.json` is the per-release result as computed on 2026-11-29 for v0.19.0 → v0.35.0.
Not part of the release tarball (`docs/` is export-ignored).
