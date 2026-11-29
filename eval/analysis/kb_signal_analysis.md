# Symbolic KB Signal Analysis

> **Legacy methodology note.** This analysis was performed on earlier
> qwen-9B / qwen-4B runs, which are not included. It supports the paper's
> qualitative discussion of KB coverage but does not back the final headline
> tables; recompute those from your own runs with
> `../paper/compute_tables.py`.

How often the HPO/KG knowledge base gives positive, zero, or contradictory
signal to LLM-proposed correct vs incorrect diagnoses.

## Cross-Model Summary

| Metric | qwen-9B | qwen-4B |
|--------|:-:|:-:|
| Total candidates scored | 1276 | 1482 |
| Correct diagnoses in DDx | 233 | 276 |
| Correct hybrid > 0 | 38.6% | 28.3% |
| Correct hybrid = 0 | 61.4% | 71.7% |
| Incorrect hybrid > 0 | 24.1% | 15.6% |
| Incorrect hybrid = 0 | 75.9% | 84.4% |
| Correct/incorrect rate ratio | 1.61× | 1.81× |
| Correct matrix < 0 | 6.4% | 8.7% |
| Incorrect matrix < 0 | 5.8% | 5.6% |
| Well-covered (≥6 HPO) correct hyb > 0 | 64.9% | 53.2% |
| Well-covered correct hyb = 0 | 35.1% | 46.8% |
| Well-covered correct matrix < 0 | 10.3% | 19.4% |

## qwen-9B

### KB Coverage of Scored Candidates

| Source | Count | % |
|--------|------:|--:|
| both | 576 | 45.1% |
| hpo | 44 | 3.4% |
| kg_only | 448 | 35.1% |
| none | 208 | 16.3% |
| **Any HPO** | **620** | **48.6%** |
| **Any KG**  | **1024** | **80.3%** |

### Hybrid Signal by Correctness

| Signal | Correct (n=233) | Incorrect (n=1043) |
|--------|:----------------------:|:-------------------------:|
| Hybrid > 0 | 90/233 (38.6%) | 251/1043 (24.1%) |
| Hybrid = 0 | 143/233 (61.4%) | 792/1043 (75.9%) |
| Hybrid ≥ 0 | 143/233 (61.4%) | 792/1043 (75.9%) |
| Matrix < 0 | 15/233 (6.4%) | 60/1043 (5.8%) |
| Matrix > 0 | 83/233 (35.6%) | 209/1043 (20.0%) |

**Positive signal ratio (correct/incorrect):** 1.61×

### Well-Covered (HPO ≥ 6 terms for correct diagnosis)

Correct diseases with ≥6 HPO terms found in scored DDx: **97**

| Signal | n | % |
|--------|--:|---:|
| Hybrid > 0 | 63/97 | 64.9% |
| Hybrid = 0 | 34/97 | 35.1% |
| Matrix < 0 | 10/97 | 10.3% |

### Poorly-Covered (HPO < 6 terms for correct diagnosis)

Correct diseases with <6 HPO terms found in scored DDx: **136**

| Signal | n | % |
|--------|--:|---:|
| Hybrid > 0 | 27/136 | 19.9% |
| Hybrid = 0 | 109/136 | 80.1% |
| Matrix < 0 | 5/136 | 3.7% |

### Incorrect Candidates with Spurious Hybrid Signal (Top 10)

Incorrect diagnoses with hybrid > 0: **251/1043 (24.1%)**

| True Dx | Wrong Dx | Hyb | Mat | Source |
|---------|----------|:---:|:---:|:------:|
| Hemangioblastoma | Choroid Plexus Papilloma | 0.850 | 0.606 | both |
| COVID-19 | Severe Acute Respiratory Syndrome C | 0.792 | 0.268 | both |
| COVID-19 | Severe Acute Respiratory Syndrome C | 0.792 | 0.268 | both |
| COVID-19 | Severe Acute Respiratory Syndrome ( | 0.792 | 0.268 | both |
| cystinosis | Distal Renal Tubular Acidosis (Type | 0.642 | 0.330 | both |
| Hypocomplementemic urticarial vascu | Eosinophilic Granulomatosis with Po | 0.639 | 0.080 | both |
| Hypoplastic left heart syndrome | Hypoplastic Left Heart Complex | 0.580 | 1.444 | both |
| Ring chromosome 15 syndrome | Coffin-Siris Syndrome | 0.529 | 0.054 | both |
| Lung adenocarcinoma | Xeroderma Pigmentosum Variant (XPV) | 0.523 | 0.047 | both |
| Lung adenocarcinoma | Second Primary Malignancy in Xerode | 0.523 | 0.047 | both |

### Correct Diagnoses with Contradictory Matrix Score

Correct diagnoses with matrix < 0: **15/233 (6.4%)**

| Correct Dx | Matrix | Hyb | Source |
|------------|:-----:|:---:|:------:|
| Migraine with aura | -0.500 | 0.000 | both |
| Rabies | -0.259 | 0.000 | both |
| Rabies | -0.259 | 0.000 | both |
| Rabies | -0.259 | 0.000 | both |
| Eosinophilic fasciitis | -0.154 | 0.000 | both |
| Eosinophilic fasciitis | -0.154 | 0.000 | both |
| Autoimmune limbic encephalitis | -0.083 | 0.000 | both |
| Waldenström macroglobulinemia | -0.067 | 0.066 | hpo |
| Pheochromocytoma | -0.062 | 0.000 | both |
| Pheochromocytoma | -0.062 | 0.000 | both |

## qwen-4B

### KB Coverage of Scored Candidates

| Source | Count | % |
|--------|------:|--:|
| both | 526 | 35.5% |
| hpo | 67 | 4.5% |
| kg_only | 692 | 46.7% |
| none | 197 | 13.3% |
| **Any HPO** | **593** | **40.0%** |
| **Any KG**  | **1218** | **82.2%** |

### Hybrid Signal by Correctness

| Signal | Correct (n=276) | Incorrect (n=1206) |
|--------|:----------------------:|:-------------------------:|
| Hybrid > 0 | 78/276 (28.3%) | 188/1206 (15.6%) |
| Hybrid = 0 | 198/276 (71.7%) | 1018/1206 (84.4%) |
| Hybrid ≥ 0 | 198/276 (71.7%) | 1018/1206 (84.4%) |
| Matrix < 0 | 24/276 (8.7%) | 67/1206 (5.6%) |
| Matrix > 0 | 75/276 (27.2%) | 149/1206 (12.4%) |

**Positive signal ratio (correct/incorrect):** 1.81×

### Well-Covered (HPO ≥ 6 terms for correct diagnosis)

Correct diseases with ≥6 HPO terms found in scored DDx: **124**

| Signal | n | % |
|--------|--:|---:|
| Hybrid > 0 | 66/124 | 53.2% |
| Hybrid = 0 | 58/124 | 46.8% |
| Matrix < 0 | 24/124 | 19.4% |

### Poorly-Covered (HPO < 6 terms for correct diagnosis)

Correct diseases with <6 HPO terms found in scored DDx: **152**

| Signal | n | % |
|--------|--:|---:|
| Hybrid > 0 | 12/152 | 7.9% |
| Hybrid = 0 | 140/152 | 92.1% |
| Matrix < 0 | 0/152 | 0.0% |

### Incorrect Candidates with Spurious Hybrid Signal (Top 10)

Incorrect diagnoses with hybrid > 0: **188/1206 (15.6%)**

| True Dx | Wrong Dx | Hyb | Mat | Source |
|---------|----------|:---:|:---:|:------:|
| Sarcoidosis | Autoimmune Granulomatous Disease (n | 1.015 | 0.030 | both |
| Lung adenocarcinoma | Xeroderma pigmentosum, variant (XPV | 1.014 | 0.030 | both |
| Lung adenocarcinoma | Xeroderma pigmentosum, variant (XPV | 1.014 | 0.030 | both |
| Lung adenocarcinoma | Xeroderma pigmentosum, variant (XPV | 1.014 | 0.030 | both |
| Lung adenocarcinoma | Xeroderma pigmentosum, variant (XPV | 1.014 | 0.030 | both |
| Lung adenocarcinoma | Xeroderma pigmentosum, variant (XPV | 1.014 | 0.030 | both |
| Stickler syndrome | Marshall syndrome (excluded) | 0.781 | 0.216 | both |
| Schizophreniform disorder | Schizophrenia, Type I (according to | 0.583 | -0.053 | both |
| desmoplastic medulloblastoma | Pineoblastoma | 0.553 | 0.112 | both |
| Opsoclonus-myoclonus syndrome | Paraneoplastic Opsoclonus-Myoclonus | 0.548 | 0.494 | both |

### Correct Diagnoses with Contradictory Matrix Score

Correct diagnoses with matrix < 0: **24/276 (8.7%)**

| Correct Dx | Matrix | Hyb | Source |
|------------|:-----:|:---:|:------:|
| Rabies | -0.259 | 0.000 | both |
| Rabies | -0.259 | 0.000 | both |
| Rabies | -0.259 | 0.000 | both |
| Rabies | -0.259 | 0.000 | both |
| Sarcoidosis | -0.181 | 0.000 | both |
| Alport syndrome | -0.140 | 0.226 | both |
| Sarcoidosis | -0.121 | 0.000 | both |
| Sarcoidosis | -0.121 | 0.000 | both |
| Pheochromocytoma | -0.062 | 0.000 | both |
| Pheochromocytoma | -0.062 | 0.000 | both |
