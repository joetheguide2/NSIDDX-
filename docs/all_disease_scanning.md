# All-Disease Scanning

Four commands that score **every disease** in the HPO or PrimeKG database
against the current patient symptom set, rather than just the handful
parsed from the LLM-generated DDx.

The scoring math is identical to the per-disease scoring described in
[scoring_mechanisms.md](scoring_mechanisms.md).  What differs is the
*display* — these commands surface the top 5 results ranked by a single
metric, letting you spot unexpected candidates the LLM may have missed.

---

## Commands

| Command | Source | Ranked by | Range |
|---|---|---|---|
| `/ddx_hpo` | HPO (12,974 diseases) | hybrid score | `[0, 1]` |
| `/ddx_hpo_matrix` | HPO | matrix score | `[-1, 1]` |
| `/ddx_kg` | PrimeKG (9,365 diseases) | hybrid score | `[0, 1]` |
| `/ddx_kg_matrix` | PrimeKG | matrix score | `[-1, 1]` |

All four read from `state.patient_hpo_ids` / `state.absent_hpo_ids`,
so they integrate seamlessly with the existing symptom management
pipeline (`/add_symptom`, `/delete_symptom`, `/extract_symptoms`,
`/patient`).

### Hybrid variants (`/ddx_hpo`, `/ddx_kg`)

```
score = 0.5 × (|A∩B| / |A|) + 0.5 × (|A∩B| / |A∪B|)
```

- **A** = patient's present HPO IDs
- **B** = disease's symptom profile (HPO present list or PrimeKG bridged IDs)
- Always positive `[0, 1]`
- Rewards diseases that explain a large fraction of what the patient *actually has*

### Matrix variants (`/ddx_hpo_matrix`, `/ddx_kg_matrix`)

```
S_j = (V_p · A_j) / |profile_j|
```

- **V_p** = patient vector (+1 present, −1 absent, 0 otherwise)
- **A_j** = disease j's profile vector (+1 expects present, −1 expects absent)
- Can be negative — contradictions between patient and disease profile penalise
- Normalised by profile size so diseases of different sizes are comparable

Both variants store their full result list in `state.symbolic_scores`,
so downstream commands (`/ask`, `/graph`, `/fol`) work immediately after
either command.

---

## Matrix Score Limitation

The matrix score normalises by **profile size** — the total number of
symptoms the disease lists in its profile (present + absent).  This
creates a bias: diseases with very small profiles can score highly
even when they explain almost nothing about the patient.

### Concrete Example

**Patient** (14 present HPO IDs):
global developmental delay, seizures, short stature, delayed speech,
intellectual disability, malar flattening, thin vermilion border,
sparse eyebrows, sparse eyelashes, thick nasal alae,
abnormality of dental enamel, hypoplasia of dental enamel,
deviated nasal septum, generalised

**Disease A** — Intellectual developmental disorder, autosomal recessive
- HPO profile size: **1** (just "intellectual disability")
- Matrix score: `1 / 1 = 1.000`
- Hybrid score: `0.5 × 1/14 + 0.5 × 1/14 = 0.071`
- Explains **1 of 14** patient symptoms

**Disease B** — 17q11.2 microduplication syndrome
- HPO profile size: **14** (overlaps with patient on 12 symptoms)
- Matrix score: `(12 − 2) / 16 = 0.625`
- Hybrid score: `0.5 × 12/14 + 0.5 × 12/14 = 0.762`
- Explains **12 of 14** patient symptoms

| Metric | Disease A | Disease B |
|---|---|---|
| Profile size | 1 | 16 |
| Matrix score | **1.000** | 0.625 |
| Hybrid score | 0.071 | **0.762** |
| Symptoms explained | 1/14 | 12/14 |

The matrix score incorrectly ranks Disease A highest because its tiny
profile lets it score a "perfect" 1.0 — the normalisation `raw / 1`
doesn't penalise the fact that it accounts for almost none of the
patient's presentation.  The hybrid score correctly ranks Disease B
first because it measures *coverage* of the patient's symptoms.

### Why This Matters

- **Matrix score** was designed for the `/score` pipeline where
  candidates are pre-filtered by the LLM's DDx — all diseases in
  that list are assumed relevant, so profile-size dominance is rare.
- **All-disease scanning** has no such filter.  Diseases with
  1–2 symptom profiles will dominate the top of the matrix ranking,
  making it clinically useless as a standalone sort.
- The **hybrid score** is immune because its denominator is always
  `|A|` (the patient's symptom count) — a disease with a tiny profile
  that happens to match one symptom caps out at `~1/|A|`.

### Recommendation

Use **hybrid** variants (`/ddx_hpo`, `/ddx_kg`) for initial exploration.
They surface the most clinically relevant candidates first.

Use **matrix** variants when you want to check for contradictions:
a disease with a high hybrid but a low matrix score is one where the
patient is missing key profile symptoms — important to know, but not
useful as a primary ranking metric.
