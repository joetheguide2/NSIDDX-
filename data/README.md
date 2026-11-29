# Data — not included

**This repository does not distribute any data.** The pipeline is public; the
ontologies, knowledge graphs, mappings, evaluation cohorts, and result files
are not. You must supply them yourself and comply with their licences.

Nothing in this directory is a data source. The tracked files are only
instructions and placeholders.

```text
data/
├── README.md      this file
├── mondo/         runtime bundle you build or supply (empty here)
├── raw/           raw HPO/MONDO downloads (gitignored)
├── hpo_data_final/ generated HPO/MONDO structures (gitignored)
├── kg.feather     PrimeKG v1.0 (gitignored)
├── shareable/     ZebraMap FAISS index + metadata (gitignored)
├── mappings/      local UMLS mapping (gitignored)
└── cache/         runtime caches (gitignored)
```

Run:

```bash
uv run python scripts/check_data.py
```

to see what is present and what each asset unlocks. By default everything will
be missing; that is expected.

---

## 1. What you need to supply

| Asset | Source | Expected path |
|---|---|---|
| `hp.obo`, `phenotype.hpoa`, `mondo.owl` | HPO / MONDO public downloads | `data/raw/` |
| Runtime ontology bundle | build with `scripts/` | `data/mondo/` |
| PrimeKG v1.0 | PrimeKG / Harvard Dataverse | `data/kg.feather` |
| ZebraMap FAISS index + metadata | ZebraMap release | `data/shareable/` |
| UMLS → disease mapping | generate under your UMLS licence | `data/mappings/umls_to_mondo_mapping.json` |
| CUPCase cohorts | CUPCase dataset | `eval/paper/cohorts/` |
| Your evaluation outputs | run `eval/evaluate.py` | `eval/paper/runs/` |

You are responsible for the terms of HPO, MONDO,
HPOA/OMIM/Orphanet/DECIPHER, PrimeKG, CUPCase, ZebraMap, UMLS, and MedEmbed.

---

## 2. Build the runtime ontology bundle

The runtime bundle is a **derived index** built from your local copies of HPO
and MONDO. It is not included.

### Step 1 — download raw ontologies

```bash
bash scripts/fetch_sources.sh
```

This writes `data/raw/hp.obo`, `data/raw/phenotype.hpoa`, and
`data/raw/mondo.owl`. Review the upstream terms before use.

### Step 2 — build HPO/MONDO structures

```bash
uv run python scripts/build_hpo_data.py
```

Outputs to `data/hpo_data_final/`:

```text
id_to_symptom.json          HP:ID → canonical name
synonym_to_symptom_id.json  surface form → HP:ID
disease_to_symptoms.json    OMIM/ORPHA disease → {present, absent}
symptom_to_diseases.json    HP:ID → {present_in, absent_in}
id_to_disease.json          disease ID → canonical name
disease_name_to_id.json     disease name variant → disease ID
mondo_to_symptoms.json      MONDO ID → merged {present, absent}
mondo_id_to_label.json      MONDO ID → label
mondo_disease_to_id.json    name/synonym → MONDO ID
mondo_xref_to_id.json       OMIM/Orphanet xref → MONDO ID
annotations.tsv             flat P-aspect annotation table
build_meta.json             counts, sources, timestamp
```

### Step 3 — build the runtime bundle

```bash
uv run python scripts/build_mondo_bundle.py
```

Outputs to `data/mondo/`:

```text
symptom_catalog.json
symptom_synonym_map.json
disease_catalog.json
disease_symptom_profiles.json
synonym_to_disease.json
```

The bundle is a local/derived artefact. Do not commit it.

### Step 4 — PrimeKG index

Place PrimeKG at `data/kg.feather`, then:

```bash
uv run python scripts/build_kg_disease_index.py
```

This writes `data/mondo/kg_disease_to_id.json`.

### Step 5 — semantic indices (optional)

```bash
uv run python scripts/build_semantic_indices.py
```

Writes MedEmbed `.npy` / `.json` caches to `data/hpo_data_final/`. Without
them, HPO/disease resolution still works through exact/substring/token
matching, but semantic fallback is disabled.

### Step 6 — check

```bash
uv run python scripts/check_data.py
```

---

## 3. PrimeKG — `data/kg.feather`

PrimeKG is a large external dataset. Download it from the
[PrimeKG project](https://zitniklab.hms.harvard.edu/projects/PrimeKG/) and
place the feather file at `data/kg.feather`.

Used by:

- `nsiddx/scanner.py` — disease-phenotype and phenotype-phenotype edges;
- `nsiddx/symbolic_engine.py` — PrimeKG matrix/hybrid scoring;
- `nsiddx/graph_engine.py` — `explains` / `linked_to` graph edges;
- `scripts/build_kg_disease_index.py`.

Without it, MONDO-only scoring, extraction, and graph rendering still work,
but `/score_kg`, `/ddx_kg`, `/score_rare`, and PrimeKG edge rendering are
disabled.

---

## 4. ZebraMap retrieval assets — `data/shareable/`

The rare-disease scanner expects a FAISS index built over ZebraMap chunks:

```text
data/shareable/faiss_index/index.faiss
data/shareable/faiss_index/index.pkl
data/shareable/metadata.pkl
```

These are not distributed here. Obtain or build them from the ZebraMap
release (Islam et al., 2026) under its terms.

---

## 5. UMLS mapping — local only

`data/mappings/umls_to_mondo_mapping.json` maps UMLS CUIs to PrimeKG disease
IDs for the rare scanner. UMLS-derived content is licence-gated and is **not**
included. If you have a UMLS licence, generate it locally as described in
[`mappings/README.md`](mappings/README.md).

Without the mapping, retrieved CUIs cannot be bridged to symbolic scores, so
`/score_rare` cannot score candidates. Every non-rare command is unaffected.

---

## 6. Caches

`data/cache/*.json` are written at runtime by `nsiddx/symptom_extractor.py`.
They are ignored by `.gitignore`; deleting them is safe.

---

## 7. Licensing responsibility

This repository distributes **code only**. Upstream data licences are your
responsibility when you fetch or rebuild any asset. In particular:

- **HPO** uses a custom licence requiring attribution, HPO release
  date/version, and no alteration of HPO content/logical relationships. HPOA
  annotations also inherit source-specific terms from OMIM, Orphanet, and
  DECIPHER.
- **MONDO** is CC BY 4.0 (Monarch Initiative).
- **PrimeKG** data is CC0 1.0; the PrimeKG codebase is MIT.
- **CUPCase** is distributed under its own terms from Hugging Face.
- **ZebraMap** is CC BY 4.0 per its release; the FAISS index is not included.
- **UMLS** content is licence-gated and is not included.

Record the exact release versions of HPO/MONDO/PrimeKG you use, and cite each
source in any publication or redistribution.
