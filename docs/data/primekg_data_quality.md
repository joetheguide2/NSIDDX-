# PrimeKG `disease_phenotype_positive` Data Quality

The `scripts/build_kg_disease_index.py` script now maps each disease name to the x_id with the most `disease_phenotype_positive` rows, scanning across all x_types (not just `x_type == "disease"`). This is correct, but **PrimeKG's data itself is the bottleneck** — the `disease_phenotype_positive` relation frequently contains **other disease names, not symptoms**.

## Examples

### Pharyngitis → x_id `25439` (16 rows)

All 16 "phenotype" rows are other diseases that **have pharyngitis as a symptom** — i.e. the relation points in the wrong direction:

```
toxic epidermal necrolysis
staphylococcal pneumonia
toxic shock syndrome
encephalitis lethargica
avian influenza
plague
poliomyelitis
leptospirosis
severe acute respiratory syndrome
... (16 total)
```

None of these are symptoms of pharyngitis (sore throat, fever, dysphagia, etc.), so a sore throat patient's HPO IDs will never bridge to them. KG score = 0.

### Tuberculosis → x_id `18076` (5 rows)

These **are** genuine symptoms:

```
Weight loss
Fever
Abnormal lung morphology
Fatigue
Cough
```

A patient with fever, cough, and fatigue will get a non-zero KG score for tuberculosis. This is the pattern that works.

## Summary

PrimeKG's `disease_phenotype_positive` data is heterogeneous — some diseases have clean symptom annotations (tuberculosis), while common diseases that double as HPO phenotype terms (pharyngitis, bronchitis) have their relationship direction inverted in the KG, making symptom-level scoring impossible without additional expansion logic.
