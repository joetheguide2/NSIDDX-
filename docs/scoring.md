# Scoring Mechanisms

The NSIDDx+ system computes **two types of scores** for every candidate disease,
giving complementary views of how well the disease fits the patient.

---

## 1. Matrix Score (Adjacency Matrix)

### Formula

```
S_j = (V_p · A_j) / |profile_j|
```

- **V_p** = patient symptom vector, length N (one entry per unique HPO ID)
  - `+1` if confirmed present
  - `-1` if explicitly denied
  - `0` otherwise
- **A** = disease adjacency matrix (N × M)
  - `+1` if the disease expects the symptom present
  - `-1` if the disease expects it absent
  - `0` otherwise
- **Normalization**: raw dot product divided by the disease's profile size
  (number of non-zero entries in its column)

### What Produces Negative Scores

| V_p (patient) | A (disease) | Product | Effect |
|:---:|:---:|:---:|---|
| `+1` (present) | `+1` (expects present) | `+1` | **match** |
| `-1` (denied) | `-1` (expects absent) | `+1` | **match** |
| `+1` (present) | `-1` (expects absent) | `-1` | **contradiction** |
| `-1` (denied) | `+1` (expects present) | `-1` | **contradiction** |

Negative scores happen when contradictions outnumber matches. This is by
design — a disease that expects symptoms the patient denies (or vice versa)
should be penalised.

### Range: `[-1, +1]`

### Sources
- **HPO matrix** (`hpo_score`): uses `A_HPO` built from HPO canonical profiles
  (has both present and absent columns, so contradictions are well-grounded)
- **KG matrix** (`kg_score`): uses `A_KG` built from PrimeKG phenotype edges
  (only `+1` entries; absent penalties come from V_p alone)

---

## 2. Hybrid Score (Inclusion + Jaccard)

### Formula

```
score = 0.5 × (|A∩B| / |A|) + 0.5 × (|A∩B| / |A∪B|)
```

Where:
- **A** = patient's present HPO IDs
- **B** = disease's symptom profile (present list for HPO, bridged IDs for KG)
- **Inclusion** = `|A∩B| / |A|` — fraction of the patient's symptoms explained
- **Jaccard** = `|A∩B| / |A∪B|` — overlap relative to the combined set

### Key Properties
- **Always positive** `[0, 1]` — no absent penalties
- **Present-only**: only the patient's confirmed symptoms are used
- **Jaccard smoothing**: a single shared symptom on a large profile scores low;
  a cluster of shared symptoms on a focused profile scores high

### Range: `[0, +1]`

---

## 3. Worked Example

17q11.2 microduplication syndrome, patient has 11 present / 2 absent symptoms.

| Score Type | Formula | Value |
|---|---|---|
| **HPO matrix** | `(11×1 − 2×1) / 16` | `0.563` |
| **KG matrix** | `(11×1 − 2×1) / 12` | `0.667` |
| **HPO hybrid** | `0.5×1.0 + 0.5×0.688` | `0.844` |
| **KG hybrid** | `0.5×0.909 + 0.5×0.769` | `0.839` |

Notice:
- The hybrid scores are higher because they ignore the two absent symptom
  contradictions
- The matrix scores still favour this disease over alternatives (next-best
  was ~0.046)
- Both views are shown in the display as `HPO_m` / `KG_m` and `HPO_h` / `KG_h`

---

## 4. When to Use Each

| Ask yourself | Look at |
|---|---|
| "Does the full disease profile fit this patient?" | Matrix scores |
| "Does the disease explain what this patient has?" | Hybrid scores |
| "Why is the matrix score lower?" | Compare with hybrid — contradictions explain the gap |
| "Is this a strong match?" | Both should be high; a high hybrid + low matrix means the patient is missing key disease symptoms |
