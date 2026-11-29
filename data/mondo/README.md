# `data/mondo/` — runtime bundle (not included)

This directory contains no data files. No ontology data is distributed.

Build the runtime bundle locally from your own HPO/MONDO sources:

```bash
bash scripts/fetch_sources.sh
uv run python scripts/build_hpo_data.py
uv run python scripts/build_mondo_bundle.py
```

Expected files after the build:

```text
symptom_catalog.json
symptom_synonym_map.json
disease_catalog.json
disease_symptom_profiles.json
synonym_to_disease.json
kg_disease_to_id.json      # from scripts/build_kg_disease_index.py
```

These are derived artefacts. Keep them local; do not commit them.

See [`../README.md`](../README.md) for the full data layout and licensing
responsibility.
