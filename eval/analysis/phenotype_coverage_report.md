# Phenotype Data Coverage Report

**Source:** the 250-case exact-match cohort (not included; construct it from CUPCase as described in the paper)

## Coverage Summary

| Metric | Count | % |
|--------|------:|---:|
| Total cases | 250 | 100% |
| HPO phenotype data | 177 | 70.8% |
| KG phenotype data | 172 | 68.8% |
| Both sources | 137 | 54.8% |
| Neither source | 38 | 15.2% |

## Phenotype Terms Per Disease (Percentiles)

| Percentile | HPO | KG |
|------------|----:|---:|
| Mean           |         18.9 |         21.9 |
| Std            |         24.7 |         50.6 |
| Median (P50)   |            8 |            5 |
| Min            |            0 |            0 |
| Max            |          113 |          594 |
| P5             |            0 |            0 |
| P10            |            0 |            0 |
| P25            |            0 |            0 |
| P75            |           28 |           26 |
| P90            |           55 |           61 |
| P95            |           77 |           71 |
| Zero (%)       |   73 (29.2%) |   78 (31.2%) |

## Distribution

| Bucket | HPO | KG |
|--------|----:|---:|
|      0 | 73 (29.2%) | 78 (31.2%) |
|    1-5 | 48 (19.2%) | 54 (21.6%) |
|   6-10 | 15 (6.0%) | 11 (4.4%) |
|  11-25 | 44 (17.6%) | 44 (17.6%) |
|  26-50 | 43 (17.2%) | 36 (14.4%) |
| 51-100 | 26 (10.4%) | 19 (7.6%) |
|   101+ | 1 (0.4%) | 8 (3.2%) |

## Notes

- HPO data: 19,944 raw HPO terms; 10,786 MONDO-merged runtime disease profiles.
- KG data: 8,100,498 knowledge edges from `data/kg.feather` (`disease_phenotype_positive` relations).
- Diseases with 0 phenotype terms exist in the name dictionary but have no symptom associations. These cases will always score 0 for HPO/KG-based metrics regardless of pipeline correctness.
