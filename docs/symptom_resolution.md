# Symptom & Disease Extraction and ID Resolution

This document describes how free-text clinical narratives become the ternary
symptom vectors used by the scoring engine (paper §3.2).

---

## 1. Symptom extraction (raw text → HPO IDs)

**Entry point:** `nsiddx/symptom_extractor.py` →
`ClinicalExtractionPipeline.extract_clinical_payload()`

1. **Section parsing** splits the LLM's structured summary into Presenting
   Symptoms, Past Medical History, and Family History. Each line is tagged
   present or absent from its `→`/`→ DENIED:` prefix and from MedSpaCy ConText
   negation.
2. **Named entity recognition** uses MedSpaCy `TargetRule` rules seeded from
   the complete synonym map (`data/mondo/symptom_synonym_map.json`, ~43k
   surface forms). Matching is literal, not ML-based NER.
3. **ID assignment** first uses the literal MedSpaCy/synonym lookup, then
   falls back to `HPOData.resolve_symptom()` (exact synonym → MedEmbed
   semantic match). Non-phenotype HPO terms are filtered with
   `HPO_NON_PHENOTYPE_IDS`.

Unresolved surface forms are dropped from the typed sets, but remain visible
in the extraction console log that is stored per case.

## 2. Disease-name extraction (DDx output → disease names)

**Entry point:** `nsiddx/cli.py` → `_parse_disease_names_from_ddx()`

Parses the `Diagnosis:` line of each DDx entry (and the legacy
`N. Evidences → Reasoning → Diagnosis` format). Each name is resolved through
`HPOData.resolve_disease()` for HPO/MONDO profiles and
`HPOData.resolve_disease_kg()` for PrimeKG candidates.

## 3. Symptom ID resolution (`nsiddx/hpo_loader.py`)

### `resolve_symptom(surface_form) → HPO ID | None`

| Step | Source |
|---|---|
| Exact synonym lookup | `data/mondo/symptom_synonym_map.json` + `_EXTRA_ALIASES` |
| MedEmbed semantic fallback | cosine similarity ≥ 0.7 over pre-computed symptom embeddings |

The synonym map contains canonical names plus OBO synonyms. Colloquial forms
not present in the map can still resolve through the semantic fallback, but
the fallback threshold was not ablated (paper, Limitations).

### `resolve_symptom_from_kg(kg_name) → HPO ID | None`

Bridges PrimeKG phenotype strings, which use canonical HPO names, through an
inverted `id_to_symptom` lookup. No semantic fallback is applied here.

## 4. Disease ID resolution (`nsiddx/hpo_loader.py`)

### `resolve_disease(name) → MONDO/OMIM/ORPHA ID | None`

Resolution hierarchy:

1. Exact name/synonym match (`data/mondo/synonym_to_disease.json`)
2. MedEmbed semantic match (cosine ≥ 0.7)
3. Forward substring (query inside a database name), preferring diseases
   that have a phenotype profile
4. Reverse substring (database name inside the query), same preference
5. Token overlap (≥ 2 shared tokens), same preference
6. Repeat 3–5 without the profile preference
7. `None`

Within each layer the longest matching disease name wins, which is the
heuristic used to prefer specific diagnoses over umbrella terms.

### `resolve_disease_kg(name) → PrimeKG x_id | None`

Uses the same exact → substring → token → semantic hierarchy against
`data/mondo/kg_disease_to_id.json`, which maps each PrimeKG disease name to
the x_id with the most `disease_phenotype_positive` edges.

Semantic caches are persisted as `.npy` files in `data/hpo_data_final/`.
When they are absent, matching silently degrades to exact/substring/token.

## 5. Known limitations

### Synonym coverage is the weakest link

The OBO synonym map covers ~1.2 surface forms per canonical HPO term. Missing
forms tend to be layperson phrasing, regional variants, abbreviations (e.g.
"SOB"), morphological variants, and compound paraphrases.

**Practical guidance:** prefer official HPO names ("Seizure", "Dyspnea",
"Abdominal pain") when entering symptoms manually.

### Negation can invert during resolution

A denied surface form can still map to an affirmative HPO term. The paper
reports 26 such cases (e.g. `DENIED: pain` → *Pain insensitivity*,
`DENIED: hemoptysis` → *Hemoptysis*). The ternary vector makes the resulting
contradiction visible at scoring time, but it cannot detect the inversion
itself.

### Disease resolution is robust but not perfect

- Substring and token fallbacks handle common variants and partial names.
- Semantic search adds latency on first use and fails below the cosine
  threshold.
- Very rare names, typos, or names far from the canonical form can resolve to
  `None` or to the wrong umbrella disease.

### PrimeKG ↔ HPO bridging is lossy

PrimeKG stores symptoms as canonical HPO name strings, not IDs. Names that
are not exact canonical forms are dropped by `kg_symptoms_to_ids()`, which
contributes to the low KG coverage reported in the paper.

### Modifier terms

The graph captures modifier relationships through PrimeKG's
`phenotype_modifier_of` edges, but the scoring layer currently enters modifier
terms as independent `+1` phenotypes. This is a documented limitation, not an
intentional design choice.
