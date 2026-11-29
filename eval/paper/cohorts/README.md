# Cohorts — user-supplied

No CUPCase files are included. Download CUPCase and place the parquet files
here if you want to use the suggested names:

```text
cup_500_random.parquet      # CUP cohort
well_250_exact.parquet      # WELL cohort
cupcase_full_3562.parquet   # full corpus, optional
```

Each file must contain at least `clean_case_presentation` and
`correct_diagnosis` columns, as expected by `eval/evaluate.py`.

See [`../../../data/README.md`](../../../data/README.md) and the CUPCase
dataset card for terms.
