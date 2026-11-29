# Graph Rendering

The graph engine produces a **clinical topology map** showing how patient
symptoms connect to candidate diseases, family history, and each other.

---

## Graph Structure

Directed multigraph built with NetworkX.

### Node Types

| Type | Meaning | Source |
|---|---|---|
| `present_symptom` | Symptom confirmed present | MedSpacy + LLM extraction |
| `absent_symptom` | Symptom explicitly denied | MedSpacy + LLM extraction |
| `pmh_present` | Past medical history condition | LLM extraction |
| `family_history` | Family member's condition | LLM extraction |
| `ddx_candidate` | Differential diagnosis candidate | HPO / PrimeKG disease resolution |

### Edge Types

| Label | Meaning | Source |
|---|---|---|
| `explains` | Disease causes / is associated with this symptom | PrimeKG `disease_phenotype_positive` |
| `complicates` | Symptom is a known complication | PrimeKG disease-phenotype edges |
| `linked_to` | Two symptoms co-occur statistically | PrimeKG `phenotype_phenotype` |
| `associated_with` | General association | PrimeKG |

---

## Edge Weight Formula

For `explains` edges (disease → symptom):

```
weight = log10(total_diseases / symptom_count) + 1
```

Where `symptom_count` is how many diseases in PrimeKG share that symptom.

| weight | Interpretation |
|---|---|
| `> 1.5` | Highly specific symptom (few diseases share it) |
| `1.0 – 1.5` | Moderately specific |
| `0.0 – 1.0` | Common symptom (many diseases share it) |

---

## Rendering Pipeline

```
cmd_graph() in `nsiddx/cli.py`
    │
    ├── graph_engine.generate_mermaid(payload, candidates)
    │       │
    │       ├── Build NetworkX graph G
    │       ├── Add symptom nodes from patient payload
    │       ├── Add disease nodes from top-5 scored candidates
    │       ├── Query PrimeKG for disease→symptom edges + weights
    │       ├── Query PrimeKG for inter-symptom edges
    │       │
    │       └── Return Mermaid code string
    │
    └── Display:
        ├── Terminal output: list of nodes, edges, weights
        ├── Matplotlib PNG (saved to disk via evaluate.py)
        └── Mermaid .mmd file (embeddable in web pages)
```

---

## Display Sections

When you run `/graph`, the output shows:

1. **Patient Presentation** — all present and absent symptom nodes
2. **Clinical History** — PMH and family history nodes
3. **Differential Explanations** — for each candidate, which symptoms
   it explains and with what weight (strongest explanations first)
4. **Inter-Symptom Associations** — PrimeKG phenotype→phenotype links
5. **Mermaid Schema** — copy-paste ready Mermaid code

---

## Data Sources

- **PrimeKG** (`data/kg.feather`): `disease_phenotype_positive` and
  `phenotype_phenotype` relations
- **Patient payload**: from `cmd_extract_graph` (MedSpacy + LLM)
- **Candidate diseases**: from the last `/score` or `/score_rare` run
