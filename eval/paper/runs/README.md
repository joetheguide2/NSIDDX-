# Result files — user-supplied

No evaluation result CSVs are included. Produce them with
`eval/evaluate.py` and place them here using the names expected by
`eval/paper/compute_tables.py`:

```text
part_1_qwen9b_semantic.csv   # CUP result file
exact_qwen9b_semantic.csv    # WELL result file
```

You can use other names if you edit the paths in `compute_tables.py`.

The schema is documented in [`../README.md`](../README.md).
