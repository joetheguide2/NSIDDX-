def calculate_hybrid_score(patient_symptoms: set, canonical_symptoms: set) -> float:
    if not patient_symptoms or not canonical_symptoms:
        return 0.0
    intersection = patient_symptoms & canonical_symptoms
    union = patient_symptoms | canonical_symptoms
    inclusion = len(intersection) / len(patient_symptoms)
    jaccard = len(intersection) / len(union) if union else 0.0
    return round(0.5 * inclusion + 0.5 * jaccard, 4)


def compile_fol_string(
    present_matched: set,
    absent_matched: set,
    disease: str,
) -> str:
    fol_terms = []
    for s in sorted(present_matched):
        fol_terms.append(f"({s})")
    for s in sorted(absent_matched):
        fol_terms.append(f"\u00ac({s})")
    if fol_terms:
        body = " \u2227 ".join(fol_terms)
        return f"[{body}] \u21d2 {disease}"
    return f"[] \u21d2 {disease}"
