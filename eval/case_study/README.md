# Case study

Walkthrough for §6 ("Case Study") and Appendix A ("Sarcoidosis Case:
Negation-Retaining Phenotype Graph").

**No case data, screenshots, run outputs, or patient narratives are included.**
The paper contains the figures; this directory documents how to reproduce the
interaction with your own runtime data.

## Sarcoidosis override walkthrough

The paper's corrected state is:

- present (7): dyspnea, hilar lymphadenopathy, mediastinal lymphadenopathy,
  pleural effusion, subcutaneous nodules, granuloma, splenomegaly
- denied (1): palpitations

The interactive sequence is:

```text
/patient <name> <case text you supply>
/summarise_chat
/extract_symptoms
/ddx
/score

# Practitioner review: remove LLM-inferred (not explicitly denied) negatives
/delete_symptom          # lists symptoms; enter the indices to remove
# or the paper-compatible alias:
/remove_symptom

# Add the finding implied by the gallium-67 scan
/add_symptom splenomegaly

/score
/graph
/fol
```

`/delete_symptom` is the original command; `/remove_symptom` is an alias that
matches the terminology used in the paper.

Present nodes are red, denied nodes grey, and DDx candidates green. Edge labels
(`explains`, `presents`, `denies`, `linked_to`, `has_history`,
`associated_with`) and PrimeKG specificity weights are described in
[`../../docs/graph_rendering.md`](../../docs/graph_rendering.md).

Regenerating the graph requires your own `data/kg.feather` and ZebraMap assets;
see [`../../data/README.md`](../../data/README.md).
