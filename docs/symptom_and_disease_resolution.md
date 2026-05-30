# Symptom & Disease Extraction and ID Resolution

## 1. Symptom Extraction (raw text → HPO IDs)

**Entry point:** `symptom_extractor.py` → `ClinicalExtractionPipeline.extract_clinical_payload()`

1. **Section parsing** — splits LLM markdown into Presenting Symptoms, Past Medical History, Family History. Negation detected via `Denies:` prefix *or* MedSpacy context analysis.
2. **Named entity recognition** — MedSpacy with `TargetRule` matcher, seeded from `synonym_to_symptom_id.json` (43,110 entries). **No ML-based NER** — matching is purely literal string lookup against this dictionary.
3. **ID assignment** — `_resolve_id(text, "SYMPTOM")` lowercases the entity text and does `self.synonym_to_hpo.get(text)` — a single dictionary lookup with **no fallback chain**.

If a term is not in the synonym map, it is silently dropped.

## 2. Disease Name Extraction (DDx output → disease names)

**Entry point:** `main.py` → `_parse_disease_names_from_ddx()`

Parses `N. Evidences → Reasoning → Diagnosis: Disease Name` format using `rsplit(':', 1)` (split at the *last* colon) to extract the disease name after the `Diagnosis:` label. The extracted name is then passed through either `HPOData.resolve_disease()` or `HPOData.resolve_disease_kg()`.

## 3. Symptom ID Resolution (`hpo_loader.py`)

### `resolve_symptom(surface_form) → HPO ID | None`

Resolution chain (single step):

| Step | Source | Coverage |
|---|---|---|
| `_synonym_to_id.get(lowercased)` | `synonym_to_symptom_id.json` + `_EXTRA_ALIASES` | 43,110 entries |

Returns `None` if not found — **no fallback chain**.

The synonym map includes all 19,943 canonical HPO names plus ~23,167 OBO synonyms and ~30 manual layperson aliases (`_EXTRA_ALIASES`). Because MedSpacy matching is literal, morphological variants ("seizures" vs "seizure") only work if both forms exist in the map.

### `resolve_symptom_from_kg(kg_name) → HPO ID | None`

Used to bridge PrimeKG phenotype strings (which use canonical HPO names) back to HPO IDs. Looks up in `_name_to_id` (built by inverting `id_to_symptom.json` — 19,943 canonical names only). No fallback. This is safe because PrimeKG stores canonical HPO names, not synonyms.

## 4. Disease ID Resolution (`hpo_loader.py`)

### `resolve_disease(name) → OMIM/ORPHA/DECIPHER ID | None`

Four-layer fallback chain:

1. **Exact match** — lowercased, direct dict lookup
2. **Substring match** — query in disease name OR disease name in query; returns the **shortest** matching name (most specific)
3. *(skipped for HPO diseases)*
4. **MedEmbed semantic search** — `abhinand/MedEmbed-large-v0.1` embeddings, cosine similarity ≥ 0.80 threshold

### `resolve_disease_kg(name) → PrimeKG x_id (MONDO-grouped) | None`

Four-layer fallback chain:

1. **Exact match** — lowercased, direct dict lookup
2. **Substring match** — same shortest-match logic
3. **Token overlap** — ≥ 1 shared word; highest overlap count wins, ties broken by shortest name
4. **MedEmbed semantic search** — same model, cosine ≥ 0.80

Both semantic fallbacks build embedding caches on first use (persisted as `.npy` files in `hpo_data_final/`), so the first call loads the model and encodes, subsequent calls load from disk.

## 5. Limitations

### Synonym coverage is the weakest link

The OBO synonym-to-symptom map has 43,110 entries for 19,943 canonical symptoms — roughly 1.2 synonyms per term. Most omitted forms are:

| Missing form | Example |
|---|---|
| Layperson colloquialisms | "belly pain" (not in map; "Abdominal pain" is) |
| Regional / dialect variants | "vomiting" is in, "being sick" is not |
| Abbreviations / acronyms | "SOB" for dyspnea (not in map) |
| Morphological variants | "seizures" plural may be absent if only "seizure" is in the OBO line |
| Symptom descriptions | "pain when urinating" vs the canonical "Dysuria" |
| Compound / multi-word paraphrases | "trouble catching breath" vs "Dyspnea" |

Only ~30 manual aliases in `_EXTRA_ALIASES` (`hpo_loader.py:25-51`) cover the most common layperson terms. Everything else depends on OBO synonym lines, which vary in completeness across HPO subtrees.

**Bottom line:** always use **official HPO names** (e.g., "Seizure", "Dyspnea", "Abdominal pain") for the best recognition rate. Using layperson paraphrases will likely result in the symptom being silently dropped.

### MedSpacy TargetRule is a literal matcher

There is no fuzzy matching, no lemmatization, no stemming. If the surface form differs by even a character (case is handled via lowercasing), it will not match. This makes the system brittle to typos, misspellings, and ad-hoc phrasing.

### Disease resolution is robust but not perfect

- The substring and token-overlap fallbacks are good for common variants and partial names.
- Semantic search works well but adds latency (~500ms on first call) and fails below 0.80 cosine threshold.
- Very rare syndromic names, names with significant typos, or names that are radically different from the canonical form may still resolve to `None`.

### No synonym coverage for diseases

Unlike symptoms, there is no separate disease synonym map. `resolve_disease` relies entirely on substring matching and semantic similarity — it cannot match "Brugada" if the canonical name is "Brugada syndrome 1" (substring match helps here), but "Brugada synd" would fail exact match and rely on semantic.

### PrimeKG ↔ HPO ID bridging is lossy

PrimeKG stores symptoms as canonical HPO name strings, not HPO IDs. The bridge function `kg_symptoms_to_ids()` maps these through `_name_to_id`, which covers only canonical names. If a PrimeKG entry uses a non-canonical name, it will silently fail to resolve. In practice PrimeKG does use canonical forms, so this is rarely an issue.

### Non-phenotype HPO terms can slip through

The extractor does not filter against `HPO_NON_PHENOTYPE_IDS` (`hpo_loader.py:70-106`). Modifier terms like "Occasional", "Recurrent", "Bilateral" can be matched by MedSpacy if they happen to appear in the synonym map. These will produce HPO IDs that are not real patient phenotypes. The scoring pipeline may compute with them, producing misleading results.
