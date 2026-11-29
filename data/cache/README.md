# Runtime caches

Files in this directory are generated at runtime and are **not included**.

| File | Written by | Contents |
|---|---|---|
| `symptom_cache.json` | `nsiddx/symptom_extractor.py` | Surface forms observed during extraction |

They are ignored by `.gitignore`. Deleting them is safe; they are rebuilt on
the next extraction run. They are intentionally excluded from version control
because they can contain terms derived from evaluated patient cases.
