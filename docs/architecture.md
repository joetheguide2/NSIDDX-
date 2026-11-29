# System Architecture

This document describes the key data sources and how they flow through the
NSIDDx+ system.

---

## Core Data Sources

### 1. HPO — Human Phenotype Ontology

| Property | Value |
|---|---|
| Raw HPO terms | 19,944 |
| Surface forms | 43,110 synonym → ID mappings |
| Raw disease profiles | 12,974 before MONDO merging |
| Runtime MONDO profiles | 10,786 (all have ≥1 present HPO term) |
| Runtime bundle | `data/mondo/*.json` (you build/supply) |
| Rebuild path | `scripts/build_hpo_data.py` → `data/hpo_data_final/` → `scripts/build_mondo_bundle.py` |

**What makes it unique**: HPO is the only source that records both **present**
and **absent** symptoms per disease. This enables the matrix score's
contradiction detection (patient-denied symptoms that a disease expects).

**Used by:**
| Module | How |
|---|---|
| `nsiddx/hpo_loader.py` | Singleton loader; resolves symptom names → HPO IDs, disease names → disease IDs, computes `hybrid_score()` |
| `nsiddx/symbolic_engine.py` | `score_ddx_diseases()` builds `A_HPO`; `compute_hybrid_score()` uses set ops directly |
| `nsiddx/symptom_extractor.py` | Bridges MedSpacy extractions to HPO IDs |
| `nsiddx/cli.py` | FOL compilation, askable symptom generation, display |

---

### 2. PrimeKG — Knowledge Graph

| Property | Value |
|---|---|
| Total edges | 8.1 million |
| Diseases | ~17,000 with phenotype data |
| Drug relations | indication, contraindication, off-label use, drug_effect |
| Format | Feather (`.feather`), loaded via Pandas |
| Index builder | `scripts/build_kg_disease_index.py` |

**What makes it unique**: Massive scale covering both rare and common diseases.
Its `disease_phenotype_positive` edges bridge symptom strings to diseases.
However, it has **no negative phenotype annotations** — so KG scores lack
the contradiction signal that HPO provides.

**Used by:**
| Module | How |
|---|---|
| `nsiddx/symbolic_engine.py` | Builds `A_KG` matrix; `compute_kg_score()` for hybrid KG scoring |
| `nsiddx/graph_engine.py` | Edge weights for disease→symptom edges via weight formula |
| `nsiddx/scanner.py` | `_build_disease_symptoms_index()` indexes by MONDO ID; drug lookup for `get_drugs()`; `_dedup_symptoms()` uses phenotype parent-child relations |
| `nsiddx/cli.py` | KG disease name resolution display |

---

### 3. MedEmbed (abhinand/MedEmbed-large-v0.1)

| Property | Value |
|---|---|
| Model | SentenceTransformer, 1024-dim embeddings |
| Use | Semantic similarity for disease name resolution + FAISS retrieval |
| Caching | Pre-computed `.npy` files avoid runtime model load |

**What makes it useful**: Unified embedding space for both symptoms and
disease names. Enables fuzzy matching when exact/substring lookups fail.

**Used by:**
| Module | How |
|---|---|
| `nsiddx/hpo_loader.py` | `resolve_disease()` and `resolve_disease_kg()` fall back to cosine similarity ≥ 0.80 when exact/substring match fails |
| `nsiddx/scanner.py` | Encodes case summaries → FAISS search for rare disease retrieval |

---

### 4. UMLS → MONDO Mapping

| Property | Value |
|---|---|
| File | `data/mappings/umls_to_mondo_mapping.json` |
| Status | **Local only, not included** — UMLS-derived content is license-gated |
| Purpose | Bridges FAISS-retrieved UMLS CUIs to PrimeKG/MONDO IDs |
| Used by | `nsiddx/scanner.py` → `_get_mondo_id()` |
| Setup | See `data/mappings/README.md` |

---

## Scoring Pipelines

There are **two independent scoring paths**, each consuming the same data
sources differently.

### Pipeline A: DDx Scoring (`score_ddx_diseases`)

```
SymptomSets (present + absent HPO IDs)
    + disease name list (from LLM DDx / manual)
    |
    ├── resolve each name → HPO disease ID + KG x_id
    ├── build symptom universe (union of all HPO IDs)
    ├── build V_p (+1 present, -1 absent, 0 otherwise)
    ├── build A_HPO (+1 present, -1 absent)
    ├── build A_KG (+1 for KG phenotypes)
    ├── S = V_p · A  (matrix multiplication)
    ├── normalize by profile size
    ├── compute hybrid scores (Inclusion+Jaccard on present sets)
    └── return DiseaseScore[4 scores + FOL + matched/contradicted lists]
```

**Output**: `DiseaseScore` dataclass per disease, sorted by matrix HPO score.

### Pipeline B: Rare Disease Scan (`RareDiseaseScanner.scan`)

```
Case summary text
    |
    ├── FAISS semantic search → top 8 disease candidates
    ├── UMLS → MONDO bridge for each candidate
    ├── resolve MONDO ID → PrimeKG symptom strings
    ├── bridge strings → HPO IDs
    ├── compute_kg_score() (hybrid formula)
    └── fallback: string-level overlap if HPO unavailable
```

**Output**: scan results with `hpo_kg_score` (hybrid). Can also be fed into
Pipeline A via `/score_rare` for matrix scores.

---

## Data Dependencies

```
            data/raw/hp.obo + mondo.owl + phenotype.hpoa
                              │
                              ▼
                    scripts/build_hpo_data.py
                              │
                              ▼
                    data/hpo_data_final/*.json
                              │
                              ▼
                  scripts/build_mondo_bundle.py
                              │
                              ▼
                    data/mondo/*.json  ◄──── data/kg.feather
                              │                    │
                              │       scripts/build_kg_disease_index.py
                              │                    │
                              ├──── nsiddx/hpo_loader.py ────┤
                              │         │                    │
                              ▼         ▼                    ▼
                      symptom_extractor  symbolic_engine  graph_engine
                              │               │                  │
                              ▼               ▼                  ▼
                           nsiddx/cli.py (CLI) ────────── nsiddx/scanner.py
                                                       (FAISS + MedEmbed)
```

All modules are loaded lazily — nothing is imported until the relevant
command runs. The `HPOData` singleton is the central hub that most modules
depend on.
