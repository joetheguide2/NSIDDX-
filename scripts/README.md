# Scripts

Data-build and reproducibility helpers. Run everything from the repository
root with `uv run python …`.

```text
scripts/
├── fetch_sources.sh            Download hp.obo, phenotype.hpoa, mondo.owl
├── build_hpo_data.py           data/raw/ → data/hpo_data_final/
├── build_mondo_bundle.py       data/hpo_data_final/ → data/mondo/
├── build_kg_disease_index.py   data/kg.feather → data/mondo/kg_disease_to_id.json
├── build_semantic_indices.py   MedEmbed → data/hpo_data_final/*.npy
└── check_data.py               Report which assets are present
```

## Build order

```bash
bash scripts/fetch_sources.sh

uv run python scripts/build_hpo_data.py
uv run python scripts/build_mondo_bundle.py
uv run python scripts/build_kg_disease_index.py   # needs data/kg.feather
uv run python scripts/build_semantic_indices.py   # needs MedEmbed + data/kg.feather
uv run python scripts/check_data.py
```

`scripts/build_hpo_data.py` is the current builder. It replaces the older
network-downloading builder, which is preserved as
`old_scripts/fetch_hpo_data_legacy.py` because it writes a different
(`hpo_cleaned_data/`) schema.

## What each script does

### `fetch_sources.sh`

Downloads the three raw ontology files into `data/raw/`. PrimeKG and the
ZebraMap FAISS assets are externally hosted and must be placed manually; the
script prints the expected paths. See [`../data/README.md`](../data/README.md).

### `build_hpo_data.py`

Parses `hp.obo`, `phenotype.hpoa`, and `mondo.owl`. Produces the OMIM/ORPHA-keyed
annotation structures, the MONDO-merged profiles, and `build_meta.json` in
`data/hpo_data_final/`. No network access.

### `build_mondo_bundle.py`

Converts the generated `data/hpo_data_final/` structures into the compact
runtime schema in `data/mondo/`. No data is distributed; this converter builds
a local bundle. It is a best-effort reconstruction of the original (unretained)
converter.

### `build_kg_disease_index.py`

Maps each PrimeKG disease name to the `x_id` with the most
`disease_phenotype_positive` edges. Writes
`data/mondo/kg_disease_to_id.json`, which is used by `nsiddx/hpo_loader.py` and
`nsiddx/graph_engine.py`.

### `build_semantic_indices.py`

Pre-computes MedEmbed embeddings for symptom names, MONDO disease labels, and
PrimeKG disease names. The resulting `.npy` / `.json` pairs in
`data/hpo_data_final/` enable the semantic fallbacks in `nsiddx/hpo_loader.py`
without loading the model at runtime.

### `check_data.py`

Prints a grouped presence/size report for every data asset and exits non-zero
if the core runtime bundle is incomplete. Useful first step after cloning.
