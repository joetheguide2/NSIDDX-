> **Historical note.** This document predates the current repository policy.
> No data is included in this repository; supply your own ontology, cohort,
> and result data as described in [`../../data/README.md`](../../data/README.md).

# Disease Profile Coverage — Why Some Diseases Have No Profiles & Why Long Names Cause Problems

## Why Some Diseases Have No HPO Symptom Profiles

HPO profiles (sets of "present" and "absent" symptoms) are only available for diseases that have been annotated with HPO terms. In our pipeline, a disease gets a profile if it has an HPO annotation from **any source** (OMIM, ORPHA, or direct MONDO-to-HPO mappings). Diseases without profiles fall into two categories:

### 1. Broad / Generic Terms (no HPO annotation exists)

These are phenotypic descriptions, not specific diseases — they exist in MONDO as classification nodes but aren't annotated with HPO:

| MONDO ID | Name | Frequency in 3562-case eval |
|----------|------|-----------------------------|
| `MONDO:0005315` | bone fracture | 39 cases |
| `MONDO:0004970` | adenocarcinoma | 22 cases |
| `MONDO:0005096` | squamous cell carcinoma | 19 cases |
| `MONDO:0000831` | thrombotic disease | 25 cases |
| `MONDO:0700063` | complete | 13 cases (now blocked) |
| `MONDO:0024492` | tumor grade 2, general grading system | 15 cases |
| `MONDO:0024493` | tumor grade 3, general grading system | 13 cases |

There's no HPO profile for "adenocarcinoma" because it's a histologic pattern, not a disease. Similarly, "tumor grade 2" is a staging descriptor. These match via reverse substring or token overlap because their short names appear inside verbose clinical queries — but even if we wanted to, we couldn't score them symptomatically.

### 2. Non-Human Animal Terms (no relevant HPO annotation)

MONDO imports veterinary terms with the suffix `", non-human animal"`. These have no human HPO profiles:

```
non-human animal disease
hepatitis, non-human animal
muscular dystrophy, non-human animal
salmonellosis, non-human animal
infectious disease, non-human animal
```

**3,404** MONDO synonyms contain "non-human animal". Example: `MONDO:1011732` ("autosomal T cell-negative, B cell-negative, NK cell-positive severe combined immunodeficiency disease with sensitivity to ionizing radiation, non-human animal") — a veterinary term with no human symptom profile. Yet it appears in the token index with 158 chars of verbose text.

### 3. Rare Diseases in MONDO Without HPO Cross-References

Of the ~115k MONDO synonyms, only **10,734** have any HPO profile. The remaining ~104k MONDO terms have no OMIM/ORPHA cross-reference OR have an xref but the xref itself lacks HPO annotations. These are genuinely rare or newly classified diseases.

---

## Why Full Descriptive Names Cause Problems

Long, verbose MONDO synonyms (150–244 characters) pollute the disease resolution in **three** ways:

### Problem 1: Token Overlap Noise

Long names contain many generic English words that accidentally match common clinical query tokens.

**Example:** The 244-char name:

```
ichthyosis follicularis, atrichia, and photophobia with or without brain
anomalies, retardation, ectodermal dysplasia, skeletal deformities, small
stature, microcephaly, cryptorchidism, renal agenesis, and deafness
```

has tokens like: `and` (5607 diseases), `with` (6326), `without` (ranked), `or` (2087), `small` (ranked), `brain` (ranked), `renal` (ranked). Any clinical query containing 2+ of these common words triggers this as a token candidate.

**Real example from the eval set:**
- Query: `"Right-sided middle cerebral artery infarct with associated mass effect and midline shift"`
- Tokens: `right-sided`, `middle`, `cerebral`, `artery`, `infarct`, `with`, `associated`, `mass`, `effect`, `and`, `midline`, `shift`
- Token `with` (6326 diseases) + `and` (5607) + `cerebral` = the 244-char long name matches via ≥2 shared tokens
- Resolves to: **IFAP syndrome** (`MONDO:0100213`) — completely wrong

### Problem 2: The Longest-Name Tiebreaker Favors Them

Within each resolution layer, ties are broken by longest disease name. Long descriptive names (150–244 chars) systematically win against short, precise names (30–60 chars).

**Example:** For query `"Perforated Meckel's diverticulum due to a fish bone"`:
- The correct match would be Meckel diverticulum (short name)
- But token overlap finds a 144-char SCID name because they share tokens `deficiency`, `cell`, `severe`
- The 144-char name wins the tiebreaker over any shorter match

### Problem 3: Suffixes Like "non-human animal" Add Irrelevant Tokens

Many long names end with `", non-human animal"`, adding tokens `non`, `human`, `animal`. These tokens are prevalent in clinical text:
- `animal` → 3463 diseases in token index
- `human` → 112 diseases
- `non` → part of many clinical terms like "non-small cell", "non-Hodgkin"

This makes it more likely that a human clinical query accidentally overlaps with a veterinary term.

### Token Explosion Stats

Total unique tokens in MONDO names >80 chars: **4,169**

The most problematic common-word tokens and their reach in the token index:

| Token | Diseases hit |
|-------|-------------|
| `of` | 16,777 |
| `in` | 2,874 |
| `and` | 5,607 |
| `with` | 6,326 |
| `type` | 10,533 |
| `cell` | 3,283 |
| `deficiency` | 3,595 |
| `syndrome` | 14,107 |
| `disease` | 6,068 |
| `animal` | 3,463 |

When a query contains any 2 of these, it triggers thousands of token-candidate diseases.

---

## Summary

| Issue | Impact | Mitigation |
|-------|--------|------------|
| No HPO profile for generic terms | 66.9% of resolved cases have profile=NO | Accept — no HPO exists |
| No HPO profile for non-human terms | ~3,400 entries pollute index | Could filter `", non-human animal"` from index |
| Long descriptive names in token overlap | Wrong disease wins tiebreaker / false token matches | Could cap description length, filter animal terms, or weigh more discriminative tokens higher |
| Generic English words as tokens | Token overlap layer is noisy | Could add stopword-like filtering to token overlap layer |

The core tension: MONDO's full descriptive names are useful for substring matching (a long description contains the query term as a substring) but harmful for token overlap matching (where short generic tokens dominate).
