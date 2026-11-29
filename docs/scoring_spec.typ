// NSIDDx+ Scoring Function — Complete Documentation
// Compile: typst compile scoring_documentation.typ scoring_documentation.pdf

#set page(margin: (x: 2.5cm, y: 2.2cm))
#set text(font: ("Libertinus Serif"), size: 11pt)
#set par(leading: 0.65em, justify: true)
#set heading(numbering: "1.1")

#let monospace(body) = block(fill: luma(240), inset: 8pt, radius: 3pt, width: 100%)[
  #set text(font: ("DejaVu Sans Mono"), size: 9pt)
  #body
]

#let c(body) = text(font: ("DejaVu Sans Mono"), size: 9pt, body)

#let mathdef(title, body) = {
  v(0.5em)
  block(
    fill: luma(248),
    inset: (x: 12pt, y: 8pt),
    radius: 4pt,
    stroke: 0.5pt + luma(200),
  )[
    #text(weight: "bold", size: 10pt, title)
    #v(0.3em)
    #body
  ]
  v(0.5em)
}

#align(center)[
  #text(size: 22pt, weight: "bold", "NSIDDx+ Scoring Function")
  #v(4pt)
  #text(size: 13pt, "Complete Mathematical and Architectural Specification")
  #v(2pt)
  #text(size: 10pt, "v2.0 — May 2026")
]
#line(length: 80%, stroke: 0.5pt)
#v(1em)

= Introduction

The NSIDDx+ system combines two independent knowledge graphs — the Human
Phenotype Ontology (HPO) and PrimeKG — to score candidate diseases against a
patient's symptom presentation. Each source has complementary strengths:

- *HPO* covers ~12,000 rare diseases with curated, structured phenotype
  profiles that include both _present_ and _absent_ symptoms.
- *PrimeKG* covers ~17,000 diseases (including many common ones) with
  _disease_phenotype_positive_ edges, but has no negative phenotype annotations.

The scoring engine reconciles these two sources into a unified rank table,
computing separate HPO and KG scores for every candidate disease, then combining
them into a single metric.

= Data Sources

== Human Phenotype Ontology (HPO)

Loaded from `data/hpo_data_final/` after a one-time build from `hp.obo`:

- `id_to_symptom.json` — 19,944 HPO ID → canonical name mappings
- `synonym_to_symptom_id.json` — 43,135 surface forms → HPO ID (MedSpacy target)
- `id_to_disease.json` — 12,974 disease ID → canonical name
- `disease_name_to_id.json` — disease name → disease ID (reverse index)
- `disease_to_symptoms.json` — per disease, lists of present and absent HPO IDs
- `symptom_to_diseases.json` — per HPO ID, which diseases include it

Disease-to-symptom profiles from HPO include both `present` (symptoms the
disease manifests) and `absent` (symptoms explicitly ruled out by the disease's
definition). These are the source of truth for the negative symptom signal.

== PrimeKG

Loaded from `data/kg.feather` (8.1M edges). The key relation for scoring is
`disease_phenotype_positive`, which maps a disease x_id to a phenotype y_name.
PrimeKG y_names match HPO canonical symptom names directly, enabling bridging to
HPO IDs via the inverted `id_to_symptom` map.

Auxiliary index files:

- `kg_disease_to_id.json` — 17,079 PrimeKG disease name strings → x_id
  (built by `build_kg_disease_index.py` using phenotype-row count to break ties)
- `kg_disease_embeddings.npy` + `kg_disease_embeddings_names.json` — pre-computed
  MedEmbed vectors for semantic fallback in disease name resolution
- `disease_embeddings.npy` + `disease_embeddings_names.json` — same for HPO

== MedEmbed Model

Both the scanner FAISS index and the disease-name semantic fallback use
`abhinand/MedEmbed-large-v0.1` via `sentence-transformers`.

= Data Structures

== SymptomSets

#monospace[
```python
@dataclass
class SymptomSets:
    present: set[str]   # HPO IDs confirmed present
    absent:  set[str]   # HPO IDs explicitly denied
```
]

The two sets that anchor all scoring: `present` (what the patient has) and
`absent` (what the patient has explicitly denied). Both contain HPO IDs,
never raw strings.

== DiseaseScore

#monospace[
```python
@dataclass
class DiseaseScore:
    disease_id:     str      # HPO/OMIM/ORPHA id, or KG x_id
    disease_name:   str      # HPO-resolved name (or query fallback)
    query_name:     str      # original name from DDx/manual list
    kg_name:        str      # PrimeKG-resolved name (or "")
    hpo_score:      float    # matrix score against HPO profile [-1, 1]
    kg_score:       float    # matrix score against PrimeKG [-1, 1]
    hpo_hybrid:     float    # hybrid score against HPO profile [0, 1]
    kg_hybrid:      float    # hybrid score against PrimeKG [0, 1]
    inclusion:      float    # |A∩B| / |A|
    jaccard:        float    # |A∩B| / |A∪B|
    matched_symptoms:  list[str]
    contradicted:      list[str]
    fol_string:     str
    askable:        list[dict]
    source:         str      # "hpo" | "kg" | "both" | "none"
```
]

Each disease in the DDx list gets one `DiseaseScore`. The `source` field
indicates which knowledge source contributed data to the score. The matrix
scores (`hpo_score`, `kg_score`) incorporate both present and absent symptoms
and range $[-1, 1]$. The hybrid scores (`hpo_hybrid`, `kg_hybrid`) use only
present symptoms with an Inclusion+Jaccard formula and range $[0, 1]$.

= Disease Name Resolution

Before any scoring, disease name strings must be resolved to canonical IDs.
Two independent resolvers run in parallel:

== HPO Disease Resolution: `resolve_disease(name)`

A 4-step chain in `HPOData` (`hpo_loader.py:254`):

1. *Exact match* — lowercased name against `disease_name_to_id` keys
2. *Substring match* — query is a substring of a disease name, or vice versa;
   returns the shortest matching name (most specific/direct)
3. *Semantic fallback* (MedEmbed) — encodes the query, computes cosine
   similarity against pre-embedded disease names; returns best match if
   threshold ≥ 0.80

If none succeed, returns `None` (disease has no HPO profile).

== PrimeKG Disease Resolution: `resolve_disease_kg(name)`

A 4-step chain in `HPOData` (`hpo_loader.py:320`):

1. *Exact match* against `kg_disease_to_id.json`
2. *Substring match* — same shortest-match logic
3. *Token overlap* — split query into tokens, find KG names sharing ≥1 token;
   rank by overlap count, then by name length (shortest preferred)
4. *Semantic fallback* (MedEmbed) — same ≥ 0.80 cosine threshold

This always runs for every disease, regardless of whether the HPO resolver
succeeded. The returned `x_id` is used for KG symptom lookup and graph display.

= The Adjacency Matrix Formulation

All scoring is expressed as a matrix multiplication:

#mathdef("Matrix Scoring Formulation")[
  $S_j = sum_(i) V_p[i] * A[i, j]$

  where:
  - $V_p$ is the patient symptom vector of length $N$ (one entry per unique
    HPO ID across all patients symptoms and all disease profiles)
  - $A$ is the disease adjacency matrix, shape $N times M$ ($N$ symptoms,
    $M$ diseases)
  - $S_j$ is the raw score for disease $j$
]

The patient vector entries are:
- $V_p[i] = +1$ if symptom $i$ is confirmed present
- $V_p[i] = -1$ if symptom $i$ is explicitly denied
- $V_p[i] = 0$ otherwise

Two adjacency matrices are built independently:
- $A_("HPO")$ from HPO canonical disease profiles
- $A_("KG")$ from PrimeKG `disease_phenotype_positive` edges

Raw scores are then _profile-normalised_: each $S_j$ is divided by the
number of symptoms in that disease's profile, bounding the result to
$[-1, +1]$.

== HPO Adjacency Matrix

For each disease $j$ with a valid HPO profile:
- $A_("HPO")[i, j] = +1$ if symptom $i$ is in the disease's `present` list
- $A_("HPO")[i, j] = -1$ if symptom $i$ is in the disease's `absent` list
- $A_("HPO")[i, j] = 0$ otherwise

Diseases without an HPO profile have a zero column in $A_("HPO")$ (no signal).

== KG Adjacency Matrix

For each disease $j$ with PrimeKG data:
- $A_("KG")[i, j] = +1$ if symptom $i$ is in the disease's _resolved_ phenotype set
  (PrimeKG string names bridged to HPO IDs via `kg_symptoms_to_ids()`)
- $A_("KG")[i, j] = 0$ otherwise

Crucially, PrimeKG has no `disease_phenotype_negative` relation, so
$A_("KG")$ contains only +1 entries. There is no negative signal from KG.

= Score Computations

== Matrix Scores (Primary)

The `score_ddx_diseases()` pipeline computes two _matrix scores_ via adjacency
matrix multiplication:

#mathdef("HPO Matrix Score")[
  $"HPOscore"_j = (sum_i V_p[i] times A_("HPO")[i, j]) / max(1, |p_j|)$

  where $|p_j|$ is the number of symptoms in the HPO profile
  (present + absent). Range $[-1, 1]$.

  The -1 entries from absent symptoms penalise: if the patient has a symptom
  that the disease profile lists as absent (or vice versa), the product
  $V_p[i] times A_("HPO")[i, j] = -1$, reducing the raw sum. Conversely, if the
  patient denies a symptom and the disease also lists it as absent, the product
  is $+1$, supporting the diagnosis.
]

#mathdef("KG Matrix Score")[
  $"KGscore"_j = (sum_i V_p[i] times A_("KG")[i, j]) / max(1, |B_j|)$

  where $B_j$ is the set of HPO IDs the disease's PrimeKG phenotypes resolve
  to. Since $A_("KG")$ has only +1 entries, only present patient symptoms
  (+1 $times$ +1 = +1) contribute positively. Absent symptoms
  (-1 $times$ +1 = -1) penalise, but this is often spurious because
  PrimeKG doesn't encode full profiles. Range $[-1, 1]$.
]

== Hybrid Scores (Secondary)

Alongside the matrix scores, the pipeline also computes a _hybrid score_ for
both data sources using the Inclusion+Jaccard formula. This formula uses only
the patient's _present_ symptoms (not absent) and measures how well the
disease's phenotype profile explains them.

#mathdef("HPO Hybrid Score")[
  $"HPOhybrid" = 0.5 times "Inclusion"(A, B) + 0.5 times "Jaccard"(A, B)$

  where:
  - $"Inclusion" = |A ∩ B| / |A|$ — fraction of the patient's symptoms
    explained by this disease
  - $"Jaccard" = |A ∩ B| / |A ∪ B|$ — overlap relative to the combined
    patient + disease symptom set
  - $A$ = patient present HPO IDs (confirmed present set)
  - $B$ = disease's HPO `present` symptom list (canonical profile)
]

#mathdef("KG Hybrid Score")[
  $"KGhybrid" = 0.5 times "Inclusion"(A, B) + 0.5 times "Jaccard"(A, B)$

  where:
  - $A$ = patient present HPO IDs
  - $B$ = PrimeKG phenotype strings bridged to HPO IDs
    (via `kg_symptoms_to_ids()`)
]

Key properties of the hybrid scores:
- *Range*: always $[0, 1]$ — never negative
- *No absent penalty*: only the patient's present symptoms factor in
- *Jaccard smoothing*: prevents a single shared symptom from dominating
  (a disease with one matching rare symptom out of two total scores higher
  than a match on one of twenty)

These scores are included in the output for interpretability, giving a
"best case" view of fit alongside the matrix scores which factor in
contradictions.

== Source Tagging

Each `DiseaseScore` carries a `source` tag based on data availability:

- *"both"* — resolved in HPO _and_ has non-zero KG phenotype set
- *"hpo"* — resolved in HPO only (no KG data)
- *"kg_only"* — not in HPO, but resolved in PrimeKG
- *"none"* — not found in either source (score is zero)

= Matched and Contradicted Symptoms

After matrix multiplication, the engine walks each symptom-disease pair to
classify the interaction (`symbolic_engine.py:367`):

- *Match* ($V_p[i] times A[i, j] > 0$):
  - $V_p[i] = +1$ → patient has it, disease says present → registered as
    `matched_symptoms`
  - $V_p[i] = -1$ → patient denies it, disease says absent → registered as
    `supporting_absent_ids` (strengthens the diagnosis)

- *Contradiction* ($V_p[i] times A[i, j] < 0$):
  - $V_p[i] = +1$ with disease absent → contradiction → `contradicted`
  - $V_p[i] = -1$ with disease present → contradiction → `contradicted`

Matches and contradictions are collected from both $A_("HPO")$ and $A_("KG")$ and
deduplicated into display lists.

= FOL String Compilation

#mathdef("First-Order Logic String")[
  $[ (t_1) ∧ (t_2) ∧ ... ∧ ¬(s_1) ∧ ¬(s_2) ] ⇒ "DiseaseName"$

  where $t_i$ are present symptom HPO canonical names and $s_j$ are absent
  symptom names that support the diagnosis. The absent set is filtered to
  symptoms in the disease's canonical profile to avoid noise.
]

Compiled by `compile_fol_string()` (`symbolic_engine.py:120`). For diseases
without an HPO profile, the FOL collapses to $[∅] ⇒ "DiseaseName"$.

= KG Symptom Lookup: `_fuzzy_kg_symptom_lookup()`

When PrimeKG symptom data is needed for a disease name string (e.g., from
the DDx list), a fuzzy resolver runs (`symbolic_engine.py:160`):

1. *Exact key match* — lowercased query against `kg_disease_symptoms` dict
2. *Substring match* — query in key or key in query; longest key wins
3. *Token overlap* (≥1 shared word) — rank by overlap count, then length

The `kg_disease_symptoms` dict has two kinds of keys:
- MONDO x_ids (numeric strings) — looked up first via `resolve_disease_kg()`
- Disease name strings (lowercased) — for fuzzy fallback

= The Scanner's Scoring Path

The `RareDiseaseScanner` (`scanner.py:238`) adds an independent scoring pathway
using FAISS vector similarity:

1. *Retrieval*: Encode the case summary with MedEmbed, search FAISS index
   for rare disease chunks by cosine similarity. Returns top-8 candidates with
   confidence scores (semantic similarity, 0–1).

2. *KG score*: For each candidate, resolve its MONDO ID to PrimeKG phenotype
   strings, bridge those to HPO IDs via `kg_symptoms_to_ids()`, then call
   `compute_kg_score()` which computes the pure inclusion metric
   $|A ∩ B| / |B|$.

3. *Fallback*: If MedEmbed scoring is unavailable, falls back to raw string
   overlap (inclusion from disease side: matching strings / total phenotype
   strings).

`compute_kg_score()` uses the same hybrid inclusion+jaccard formula described
in the Hybrid Scores section above. This is the same formula used by
`HPOData.hybrid_score()` for HPO profiles.

The scanner's `hpo_kg_score` is a separate channel from the
`score_ddx_diseases()` pipeline. When `/score_rare` is run, it feeds the
scanner's disease names through the same matrix scoring pipeline, producing
all four scores (matrix HPO, matrix KG, hybrid HPO, hybrid KG).

= Askable Symptoms

#mathdef("Askable Symptom Selection")[
  For each disease $j$ with an HPO profile, unconfirmed symptoms from its
  canonical profile are ranked by _specificity_:

  $"specificity" = |S_i|$

  Lower specificity = rarer symptom = more informative for discrimination.

  Symptoms in the disease's `absent` list are prioritised (specificity = 0)
  because confirming their absence strengthens the diagnosis. Top-$n$
  (default 8) are returned per disease.

  Across $top_k$ diseases, the `generate_askable_list()` function collects
  all candidate symptoms, deduplicates by HPO ID, and ranks by how many
  diseases each symptom appears in (higher = more differentiating power).
]

= End-to-End Scoring Flow

```
Patient Text
    |
    v
MedSpacy + LLM Structured Summary
    |
    v
HPO ID Extraction
    ├── present set (confirmed symptoms)
    └── absent  set (explicitly denied)
    |
    v
Disease List (from LLM DDx / scan / manual)
    |
    v
┌────────────────────────────────────────────────────┐
│              score_ddx_diseases()                   │
│                                                     │
│  For each disease name:                             │
│    ├── resolve_disease(name)       → HPO ID        │
│    └── resolve_disease_kg(name)    → KG x_id       │
│                                                     │
│  Build SymptomUniverse (union of all HPO IDs)       │
│  Build V_p (patient vector, length N)               │
│  Build A_HPO (adjacency from HPO profiles)          │
│  Build A_KG  (adjacency from PrimeKG phenotypes)    │
│                                                     │
│  S_HPO = V_p · A_HPO                                │
│  S_KG  = V_p · A_KG                                 │
│                                                     │
│  Normalise by profile size                          │
│  Compute hybrid scores (Inclusion+Jaccard)          │
│  Compute matched/contradicted lists                 │
│  Compile FOL string                                 │
│  Collect askable symptoms                           │
│                                                     │
│  Return list[DiseaseScore] sorted by matrix hpo     │
└────────────────────────────────────────────────────┘
    |
    v
_display_scores(scores)
    ├── Ranked table (rank, query_name, HPO_m, KG_m, HPO_h, KG_h, Source)
    ├── Resolution sub-lines (HPO→, KG→) when name differs
    └── Top-3 FOL strings
```

= Evaluation Pipeline

The `evaluate.py` script runs the full pipeline and saves:

- ddx/: scores.json, score_output.txt (score table), graph.png + .mmd
  (topology graph with DDx candidates), graph_output.txt (topology text)
- rare/: scan_results.json, scores.json, score_output.txt,
  graph.png + .mmd, graph_output.txt
- *Root*: chat_summary.txt, ddx.txt, extracted_symptoms.json,
  llm_fol.txt (LLM-generated FOL), extract_fol.txt (MedSpacy-based FOL)

The DDx and rare disease graphs share the same symptom nodes but have
different candidate disease nodes — DDx from the LLM's differential, rare
from the FAISS scanner. Both are rendered via `graph_engine.generate_mermaid()`
which builds a NetworkX directed graph and produces both a Matplotlib PNG
and a Mermaid diagram.

= Key Design Decisions

1. *No bridging embedding*: HPO and PrimeKG pipelines run independently.
   Symptoms are resolved to HPO IDs via lookup; PrimeKG y_names are bridged
   to HPO IDs by matching against the inverted `id_to_symptom` map. There
   is no MedEmbed embedding used to link symptoms across the two sources.

2. *PrimeKG hybrid scoring*: PrimeKG's `disease_phenotype_positive` doesn't
   encode full symptom profiles. The hybrid score uses Inclusion+Jaccard
   (present-only), while the matrix score includes absent penalties from the
   patient vector. Both are displayed for comparison.

3. *KG disease ID selection favours phenotype count*: When multiple x_ids
   map to the same canonical disease name, the one with the most
   `disease_phenotype_positive` rows wins — even if its `x_type` is not
   `disease` (it could be `effect` or `phenotype`). This maximises the
   available signal.

4. *Scanner and scorer are independent*: The scanner uses FAISS semantic
   similarity for retrieval and a separate KG inclusion score for each
   candidate. The `/score_rare` command re-scores those same candidates
   through the full matrix pipeline, giving a consistent comparison with
   the DDx results.

5. *No combined score*: The pipeline no longer computes a weighted combined
   score. Matrix and hybrid scores are displayed independently for full
   transparency, letting the clinician weigh both signals.

= Limitations

- Common diseases (pneumonia, pharyngitis) often have zero or noisy
  `disease_phenotype_positive` rows in PrimeKG. Their KG score is 0, and
  they may not be in HPO at all, producing zero scores. This is acceptable —
  the common DDx is handled by the LLM and clinical judgment.
- The token-overlap fallback in KG disease name resolution can pick wrong
  matches when names share common words (e.g., "Parvovirus B19" matched to
  "ear infection" via the token "B19" → "19").
- The `intermittent` → `HP:0031796` mapping in the HPO synonym file produces
  a false-positive frequency term in symptom sets.
