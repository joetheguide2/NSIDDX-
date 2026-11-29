# PrimeKG and HPO Data — Full Counts Pipeline

> **Reference counts; no data included.** This document records counts from the
> authors' build for context. No data is distributed with the repository.
> `data/hpo_data_final/` is the generated, OMIM/ORPHA-keyed HPO bundle;
> `data/mondo/` is the local, MONDO-merged runtime bundle you build. The paper
> reports 10,786 disease profiles, 11,525 annotated HPO terms, 43,110 surface
> forms, and 115,346 disease name/synonym mappings for its build. Appendix C
> notes that older documents may report pre-filter counts.

## 1. HPO Source Data

### 1.1 Raw sources (`data/hpo_data_final/build_meta.json`)

| Source | Description | Count |
|--------|-------------|-------|
| `hp.obo` | HPO ontology (all HPO terms) | **19,944** canonical HPO terms |
|  | → `synonym_to_symptom_id.json` | **43,110** total surface forms (canonical + OBO synonyms) |
| `phenotype.hpoa` | HPO-Annotation (disease-to-phenotype) | **264,965** annotation rows filtered to P (phenotype) aspect |
| `mondo.owl` | MONDO disease ontology | **115,226** name/synonym → MONDO entries |
|  |  | **20,667** OMIM/ORPHA → MONDO xrefs |

### 1.2 Why 19,944 HPO terms → 11,525 indexed symptoms

The `symptom_to_diseases.json` (and the new `symptom_catalog.json`) only includes HPO terms that appear in **at least one** disease annotation in `phenotype.hpoa`. The **8,419** terms dropped are HPO terms that exist in the ontology but have **zero annotations** — they are defined in `hp.obo` but never linked to any disease.

These are typically:
- Modifier terms like `HP:0012823` (Clinical modifier)
- Mode-of-inheritance terms like `HP:0000005` (Autosomal dominant inheritance)
- Very rare or new HPO terms not yet annotated

### 1.3 From OMIM/ORPHA profiles → unified MONDO profiles

| Step | Action | Count |
|------|--------|-------|
| 1 | Raw disease profiles (OMIM/ORPHA/DECIPHER from HPOA) | **12,974** |
| 2 | MONDO.owl xrefs group multiple IDs (e.g. OMIM:181000 + ORPHA:797 → MONDO:0008399) | 20,667 xrefs |
| 3 | MONDO-merged profiles (deduplicated HPO entries across merged sources) | **10,734** (old) / **10,786** (new) |
| 4 | → `disease_symptom_profiles.json` | **10,786** profiles, all with ≥1 present HPO (median 16, max 233) |
| 5 | → `synonym_to_disease.json` | **115,346** name/synonym → disease ID mappings |
| 6 | → `disease_catalog.json` | **10,786** disease entries with label + identifiers (the runtime bundle keeps only label + synonyms) |

### 1.4 Current runtime data (`data/mondo/`)

| File | Entries | Description |
|------|---------|-------------|
| `symptom_catalog.json` | **11,525** | HPO ID → label + synonyms (only annotated terms) |
| `symptom_synonym_map.json` | **43,110** | Synonym string → HPO ID (all surface forms) |
| `disease_symptom_profiles.json` | **10,786** | Disease ID → {label, present[], absent[]} |
| `disease_catalog.json` | **10,786** | Disease ID → label + synonyms (cross-refs stripped in the runtime bundle) |
| `synonym_to_disease.json` | **115,346** | Synonym string → disease ID(s) |
| `kg_disease_to_id.json` | **17,079** | PrimeKG disease name → best x_id |

---

## 2. PrimeKG Data Pipeline

### 2.1 Raw `data/kg.feather`

PrimeKG v1.0 stored as a **380 MB Apache Feather** file at the repo root. Total:

| Metric | Count |
|--------|-------|
| Total edges | **8,100,498** |
| Relation types | **30** |
| Unique x_id (disease) names | **17,080** |

#### Edge type breakdown

| Relation | Edges |
|----------|-------|
| `anatomy_protein_present` | 3,036,406 |
| `drug_drug` | 2,672,628 |
| `protein_protein` | 642,150 |
| `bioprocess_protein` | 289,610 |
| **`disease_phenotype_positive`** | **300,634** |
| `disease_protein` | 160,822 |
| `cellcomp_protein` | 166,804 |
| `drug_effect` | 129,568 |
| `bioprocess_bioprocess` | 105,772 |
| `pathway_pathway` | 85,292 |
| `disease_disease` | 64,388 |
| `contraindication` | 61,350 |
| `drug_protein` | 51,306 |
| `anatomy_protein_absent` | 39,774 |
| `phenotype_phenotype` | 37,472 |
| `anatomy_anatomy` | 28,064 |
| `molfunc_molfunc` | 27,148 |
| `indication` | 18,776 |
| Other (11 types) | ~82,000 |

### 2.2 Disease phenoptype data (`disease_phenotype_positive`)

| Metric | Count |
|--------|-------|
| Total `disease_phenotype_positive` edges | **300,634** |
| Unique disease x_ids with ≥1 phenotype edge | **14,329** |
| Unique phenotype y_name strings | **16,143** |
| Median symptoms per disease | 8 |
| Mean symptoms per disease | 21.0 |
| Max symptoms per disease | 2,397 |

### 2.3 `kg_disease_to_id.json` — mapping disease names to x_ids

Built by `scripts/build_kg_disease_index.py`:

```
1. Collect all unique x_name from x_type=='disease' rows     → 17,080 names
2. For each disease name, find ALL (name, x_id) pairs        → ~25k pairs
3. For each x_id, count disease_phenotype_positive rows
4. Pick the x_id with the MOST phenotype rows per name        → 17,079 entries
```

This catches cases like "pharyngitis" where the MONDO: entry has 0 phenotype annotations but the HPO-phenotype entry has 16.

| Format | Count |
|--------|-------|
| `kg_disease_to_id.json` entries | **17,079** |
| x_ids that are numeric (HPO style) | 15,879 |
| x_ids that are `MONDO:` prefixed | 0 |
| x_ids that are underscore-separated (composite) | 1,200 |

### 2.4 The full pipeline: 17,079 → 9,261

Two parallel paths exist:

**Path A: kg_disease_to_id.json — name-to-x_id mapping for name-based lookup**
```
kg_disease_to_id.json                                    17,079  disease name → best x_id
    │  (17,079 entries map to 16,890 unique x_ids — multiple names can share an x_id)
    │
    │  Does this x_id have disease_phenotype_positive edges in data/kg.feather?
    ▼
x_id has phenotype data                                   9,768  (can score this disease)
x_id has NO phenotype data                                7,122  (known name but no symptom data)
```
The 7,122 unique x_ids with no phenotype data are names mapped to PrimeKG diseases
that are never linked to symptoms (non-standard entities, edge cases, or umbrella terms).

**Path B: rank_all_kg_diseases() — iterates ALL phenotype-bearing x_ids from data/kg.feather**
```
Unique x_ids with disease_phenotype_positive edges       14,329
    │
    │  Filter: id must match k.isdigit() or 'MONDO:' or '_'
    │  All 14,329 pass (numeric or underscore format)
    │
    ├─ Also indexed by lowercase disease_name for name-based lookup → ~14k more entries
    │
    ▼
HPO-bridgeable (exact match via kg_symptoms_to_ids)         9,261   (64.6% of 14,329)
    ↓
HPO-bridgeable (substring match via resolve_symptom)     ~9,835   (68.6% of 14,329,  approximate — depends on matching algorithm)

Unbridgeable (even with substring)                       ~4,494   (31.4%,  approximate — same caveat)
```

### 2.5 What are the ~4,494 unbridgeable diseases?

| Category | Count | % | Description |
|----------|-------|---|-------------|
| HPO-phenotype-as-disease | ~3,982 | 88% | Single clinical findings (e.g. "Hitchhiker thumb", "Anomaly of lower limb diaphyses") that PrimeKG treats as disease nodes. These are valid HPO terms, not MONDO diseases. |
| Anatomical/secondary | ~260 | 6% | "Cyst of the ductus choledochus", "Hyperplasia of the maxilla" |
| Cancer umbrella terms | ~105 | 2% | "Malignant neoplasm of CNS" — usually covered by MONDO: equivalents |
| Infectious disease | ~74 | 2% | Broad infection categories |
| Other (hereditary, idiopathic, trauma) | ~73 | 2% | Minor categories |

**Every sampled unbridgeable disease name resolves to an HPO ID via `resolve_symptom()`.** These are not real diseases in the MONDO/OMIM/ORPHA sense — they are granular clinical findings that PrimeKG incorrectly elevates to "disease" status with their own phenotype sub-edges. We are not missing clinically meaningful diagnoses.

### 2.6 Scanner runtime indexing (`scanner.py:_build_disease_symptoms_index()`)

At runtime, the scanner loads `data/kg.feather` and indexes:

| Step | Count |
|------|-------|
| x_ids grouped from `disease_phenotype_positive` | **14,329** |
| After `_dedup_symptoms()` (removes child phenotypes when parent present) | ~14,329 (few removed) |
| Also indexed by lowercase disease_name for name-based lookup | +~14k name-key entries |
| → `disease_symptoms` dict total size | ~28k entries |
| HPO-bridged IDs via `kg_symptoms_to_ids()` → `disease_hpo_ids` | **~9,261** x_ids |

### 2.7 Drug edges (for treatment display)

| Relation | Count |
|----------|-------|
| `indication` | 18,776 |
| `contraindication` | 61,350 |
| `off-label use` | 5,136 |
| `drug_effect` | 129,568 |

### 2.8 Key contrast: MONDO/HPO vs PrimeKG

| Aspect | MONDO/HPO | PrimeKG |
|--------|-----------|---------|
| Source | HPOA annotations, MONDO ontology | PrimeKG v1.0 graph |
| Disease count | 10,786 profiles | 14,329 w/ pheno data |
| Has HPO IDs? | Yes (native) | Requires bridge |
| Symptom count | 11,525 HPO terms | 16,143 string labels |
| Profile coverage | 100% have ≥1 present HPO | Not all bridgeable |
| Max symptoms | 233 | 2,397 |
| Score formula | Inclusion + Jaccard hybrid | Same hybrid on bridged IDs |
