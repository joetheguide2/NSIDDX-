"""
symbolic_engine.py — MONDO + PrimeKG scoring
=============================================
Two independent scoring pipelines sharing the same data structures:

  1. MONDO scoring  — uses HPO disease_to_symptoms profiles, resolved via HPO/MONDO names
  2. PrimeKG scoring — uses data/kg.feather disease_phenotype edges, bridged via HPO canonical names

All symptom inputs are HPO ID sets from patient extraction.
Semantic matching is NOT used here — it lives only in scanner.py (rare disease scanner).
"""

from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class SymptomSets:
    present: set[str] = field(default_factory=set)
    absent:  set[str] = field(default_factory=set)


@dataclass
class DiseaseScore:
    disease_id:          str
    disease_name:        str
    query_name:          str
    mondo_score:         float = 0.0
    kg_score:            float = 0.0
    mondo_hybrid:        float = 0.0
    kg_hybrid:           float = 0.0
    matched_symptoms:    list[str] = field(default_factory=list)
    contradicted:        list[str] = field(default_factory=list)
    fol_string:          str = ""
    askable:             list[dict] = field(default_factory=list)
    source:              str = ""


# ---------------------------------------------------------------------------
# FOL compiler
# ---------------------------------------------------------------------------

def compile_fol_string(
    present_hpo_ids: set[str],
    absent_hpo_ids:  set[str],
    disease_name:    str,
) -> str:
    from nsiddx.hpo_loader import hpo

    present_terms = sorted(hpo.symptom_name(h) for h in present_hpo_ids)
    absent_terms  = sorted(hpo.symptom_name(h) for h in absent_hpo_ids)

    fol_present = " ∧ ".join(f"({t})" for t in present_terms)
    fol_absent  = " ∧ ".join(f"¬({t})" for t in absent_terms)

    if fol_present and fol_absent:
        body = f"{fol_present} ∧ {fol_absent}"
    elif fol_present:
        body = fol_present
    elif fol_absent:
        body = fol_absent
    else:
        body = "∅"

    return f"[ {body} ] ⇒ {disease_name}"


# ---------------------------------------------------------------------------
# MONDO / HPO scoring — uses disease_to_symptoms.json profiles
# ---------------------------------------------------------------------------

def _score_one_mondo(
    present: set[str],
    absent: set[str],
    disease_id: str,
    disease_name: str,
    query_name: str,
    hpo,
    d_present: set[str],
    d_absent: set[str],
    confirmed: set[str],
) -> DiseaseScore:
    profile_size = len(d_present) + len(d_absent)
    if profile_size == 0:
        return DiseaseScore(
            disease_id=disease_id, disease_name=disease_name,
            query_name=query_name, source="mondo",
        )

    match_present = present & d_present
    match_absent  = absent & d_absent
    contra_pa     = present & d_absent
    contra_ap     = absent & d_present

    raw = (len(match_present) + len(match_absent)
           - len(contra_pa) - len(contra_ap))
    mondo_score = round(raw / profile_size, 4)

    if present and d_present:
        inter = present & d_present
        union = present | d_present
        mondo_hybrid = round(
            0.5 * len(inter) / len(present)
            + 0.5 * len(inter) / len(union), 4
        )
    else:
        mondo_hybrid = 0.0

    matched_names = [hpo.symptom_name(s) for s in sorted(match_present)]
    contradicted_names = sorted(
        hpo.symptom_name(s)
        for s in (contra_pa | contra_ap)
    )

    fol = compile_fol_string(match_present, match_absent, disease_name)
    askable = hpo.askable_symptoms(disease_id, confirmed_hpo_ids=confirmed)

    return DiseaseScore(
        disease_id=disease_id,
        disease_name=disease_name,
        query_name=query_name,
        mondo_score=mondo_score,
        mondo_hybrid=mondo_hybrid,
        matched_symptoms=matched_names,
        contradicted=contradicted_names,
        fol_string=fol,
        askable=askable,
        source="mondo",
    )


def score_ddx_diseases_mondo(
    symptoms: SymptomSets,
    disease_name_list: list[str],
) -> list[DiseaseScore]:
    """
    Score LLM-proposed diseases against MONDO/HPO profiles.
    No PrimeKG involvement. No semantic matching.
    """
    from nsiddx.hpo_loader import hpo

    present = symptoms.present
    absent = symptoms.absent
    confirmed = present | absent

    results: list[DiseaseScore] = []
    for name in disease_name_list:
        disease_id = hpo.resolve_disease(name)
        if disease_id:
            d_name = hpo.disease_name(disease_id)
            d_present = hpo.disease_present_ids(disease_id)
            d_absent = hpo.disease_absent_ids(disease_id)
        else:
            d_name = name
            d_present = set()
            d_absent = set()
            disease_id = ""

        ds = _score_one_mondo(
            present, absent, disease_id, d_name, name,
            hpo, d_present, d_absent, confirmed,
        )
        results.append(ds)

    results.sort(key=lambda x: x.mondo_score, reverse=True)
    return results


def rank_all_mondo_diseases(symptoms: SymptomSets) -> list[DiseaseScore]:
    """
    Score every disease in the HPO database against patient symptoms.
    Iterates both HPO-keyed profiles (OMIM/ORPHA) and MONDO-keyed profiles.
    """
    from nsiddx.hpo_loader import hpo

    present = symptoms.present
    absent = symptoms.absent
    confirmed = present | absent

    results: list[DiseaseScore] = []

    # Unified disease profiles (MONDO, OMIM, ORPHA)
    for disease_id in hpo._profile_for_id:
        d_name = hpo.disease_name(disease_id)
        d_present = hpo.disease_present_ids(disease_id)
        d_absent = hpo.disease_absent_ids(disease_id)

        ds = _score_one_mondo(
            present, absent, disease_id, d_name, d_name,
            hpo, d_present, d_absent, confirmed,
        )
        if ds.source == "mondo":
            results.append(ds)

    # Dedup by disease name: if two entries share the same name,
    # keep only the one with the highest score (larger profile wins).
    seen: dict[str, DiseaseScore] = {}
    for ds in results:
        nk = ds.disease_name.lower()
        if nk in seen:
            existing = seen[nk]
            if ds.mondo_score > existing.mondo_score:
                seen[nk] = ds
            elif ds.mondo_score == existing.mondo_score and len(ds.matched_symptoms) > len(existing.matched_symptoms):
                seen[nk] = ds
        else:
            seen[nk] = ds
    results = list(seen.values())

    results.sort(key=lambda x: x.mondo_score, reverse=True)
    return results


# ---------------------------------------------------------------------------
# PrimeKG-only scoring — uses data/kg.feather disease symptom edges
# ---------------------------------------------------------------------------

def score_ddx_diseases_kg(
    symptoms: SymptomSets,
    disease_name_list: list[str],
    kg_disease_symptoms: dict[str, set[str]],
) -> list[DiseaseScore]:
    """
    Score LLM-proposed diseases against PrimeKG data only.
    No MONDO/HPO disease profiles involved.
    """
    from nsiddx.hpo_loader import hpo

    present = symptoms.present
    absent = symptoms.absent
    confirmed = present | absent

    results: list[DiseaseScore] = []
    for name in disease_name_list:
        kg_xid = hpo.resolve_disease_kg(name)
        kg_syms_raw = set()
        if kg_xid and kg_xid in kg_disease_symptoms:
            kg_syms_raw = kg_disease_symptoms[kg_xid]
        if not kg_syms_raw:
            kg_syms_raw = _fuzzy_kg_symptom_lookup(name, kg_disease_symptoms)
        if kg_syms_raw:
            kg_ids = hpo.kg_symptoms_to_ids(list(kg_syms_raw))
        else:
            kg_ids = set()

        if not kg_ids:
            results.append(DiseaseScore(
                disease_id=kg_xid or "",
                disease_name=name,
                query_name=name,
                source="kg",
            ))
            continue

        match_present = present & kg_ids
        contra_absent = absent & kg_ids
        raw = len(match_present) - len(contra_absent)
        kg_score = round(raw / len(kg_ids), 4)

        if present:
            inter = present & kg_ids
            union = present | kg_ids
            kg_hybrid = round(
                0.5 * len(inter) / len(present)
                + 0.5 * len(inter) / len(union), 4
            )
        else:
            kg_hybrid = 0.0

        d_name = hpo.kg_disease_name(kg_xid) or name

        matched_names = [hpo.symptom_name(s) for s in sorted(match_present)]
        contradicted_names = [hpo.symptom_name(s) for s in sorted(contra_absent)]
        fol = compile_fol_string(match_present, set(), d_name)

        results.append(DiseaseScore(
            disease_id=kg_xid or "",
            disease_name=d_name,
            query_name=name,
            kg_score=kg_score,
            kg_hybrid=kg_hybrid,
            matched_symptoms=matched_names,
            contradicted=contradicted_names,
            fol_string=fol,
            askable=[],
            source="kg",
        ))

    results.sort(key=lambda x: x.kg_score, reverse=True)
    return results


def rank_all_kg_diseases(
    symptoms: SymptomSets,
    kg_disease_symptoms: dict[str, set[str]],
) -> list[DiseaseScore]:
    """
    Score every disease in PrimeKG against patient symptoms.
    """
    from nsiddx.hpo_loader import hpo

    present = symptoms.present
    absent = symptoms.absent
    confirmed = present | absent

    id_keys = sorted(
        k for k in kg_disease_symptoms
        if k.isdigit() or k.startswith("MONDO:") or "_" in k
    )

    results: list[DiseaseScore] = []
    for x_id in id_keys:
        raw_strings = kg_disease_symptoms[x_id]
        if not raw_strings:
            continue

        kg_ids = hpo.kg_symptoms_to_ids(list(raw_strings))
        if not kg_ids:
            continue

        match_present = present & kg_ids
        contra_absent = absent & kg_ids
        raw = len(match_present) - len(contra_absent)
        kg_score = round(raw / len(kg_ids), 4)

        if present:
            inter = present & kg_ids
            union = present | kg_ids
            kg_hybrid = round(
                0.5 * len(inter) / len(present)
                + 0.5 * len(inter) / len(union), 4
            )
        else:
            kg_hybrid = 0.0

        matched_names = [hpo.symptom_name(s) for s in sorted(match_present)]
        contradicted_names = [hpo.symptom_name(s) for s in sorted(contra_absent)]

        d_name = hpo.kg_disease_name(x_id) or x_id
        fol = compile_fol_string(match_present, set(), d_name)

        results.append(DiseaseScore(
            disease_id=x_id,
            disease_name=d_name,
            query_name=d_name,
            kg_score=kg_score,
            kg_hybrid=kg_hybrid,
            matched_symptoms=matched_names,
            contradicted=contradicted_names,
            fol_string=fol,
            askable=[],
            source="kg",
        ))

    results.sort(key=lambda x: x.kg_score, reverse=True)
    return results


# ---------------------------------------------------------------------------
# Hybrid KG score (Inclusion + Jaccard)
# ---------------------------------------------------------------------------

def compute_kg_score(
    patient_hpo_ids: set[str],
    disease_kg_symptoms: set[str],
) -> dict:
    """
    Hybrid Inclusion + Jaccard score for a single disease against a patient.

    Used by scanner.py to score FAISS-retrieved rare-disease candidates whose
    symptoms are stored as raw PrimeKG y_name strings. The raw strings are
    bridged to HPO IDs via hpo.kg_symptoms_to_ids() before scoring.

    Returns a dict compatible with HPOData.hybrid_score():
        {
            "score":              round(inclusion/2 + jaccard/2, 4),
            "inclusion":          round(inclusion, 4),
            "jaccard":            round(jaccard, 4),
            "intersection_ids":   [...],
            "intersection_names": [...],
            "a_size":             len(patient_hpo_ids),
            "b_size":             len(b_hpo_ids),
        }
    """
    from nsiddx.hpo_loader import hpo

    if not patient_hpo_ids or not disease_kg_symptoms:
        return {
            "score": 0.0, "inclusion": 0.0, "jaccard": 0.0,
            "intersection_ids": [], "intersection_names": [],
            "a_size": len(patient_hpo_ids), "b_size": 0,
        }

    b_hpo_ids = hpo.kg_symptoms_to_ids(list(disease_kg_symptoms))
    if not b_hpo_ids:
        return {
            "score": 0.0, "inclusion": 0.0, "jaccard": 0.0,
            "intersection_ids": [], "intersection_names": [],
            "a_size": len(patient_hpo_ids), "b_size": 0,
        }

    intersection = patient_hpo_ids & b_hpo_ids
    union        = patient_hpo_ids | b_hpo_ids
    inclusion    = len(intersection) / len(patient_hpo_ids)
    jaccard      = len(intersection) / len(union)
    score        = round(0.5 * inclusion + 0.5 * jaccard, 4)

    return {
        "score":              score,
        "inclusion":          round(inclusion, 4),
        "jaccard":            round(jaccard, 4),
        "intersection_ids":   sorted(intersection),
        "intersection_names": [hpo.symptom_name(h) for h in sorted(intersection)],
        "a_size":             len(patient_hpo_ids),
        "b_size":             len(b_hpo_ids),
    }


# ---------------------------------------------------------------------------
# Fuzzy KG symptom lookup (kept, no semantic)
# ---------------------------------------------------------------------------

def _fuzzy_kg_symptom_lookup(
    query_name: str,
    kg_disease_symptoms: dict[str, set[str]],
) -> set[str]:
    key = query_name.lower().strip()

    if key in kg_disease_symptoms:
        return kg_disease_symptoms[key]

    kg_names = {
        k for k in kg_disease_symptoms
        if not k.startswith("MONDO:") and not k.isdigit()
        and not "_" in k
    }

    candidates = []
    for kg_name in kg_names:
        kn = kg_name.lower().strip()
        if key in kn or kn in key:
            candidates.append(kg_name)
    if candidates:
        best = max(candidates, key=len)
        return kg_disease_symptoms[best]

    query_tokens = set(key.split())
    candidates = []
    for kg_name in kg_names:
        kn = kg_name.lower().strip()
        kg_tokens = set(kn.split())
        shared = query_tokens & kg_tokens
        if len(shared) >= 1:
            candidates.append((len(shared), len(kg_name), kg_name))
    if candidates:
        candidates.sort(key=lambda x: (-x[0], x[1]))
        best = candidates[0][2]
        return kg_disease_symptoms[best]

    return set()


# ---------------------------------------------------------------------------
# Askable symptom list
# ---------------------------------------------------------------------------

def generate_askable_list(
    disease_scores: list[DiseaseScore],
    confirmed_hpo_ids: set[str],
    top_diseases: int = 5,
    questions_per_disease: int = 4,
) -> list[dict]:
    from nsiddx.hpo_loader import hpo

    symptom_disease_map: dict[str, dict] = {}

    for ds in disease_scores[:top_diseases]:
        if not ds.disease_id:
            continue
        askable = hpo.askable_symptoms(
            ds.disease_id,
            confirmed_hpo_ids=confirmed_hpo_ids,
            top_n=questions_per_disease,
        )
        for entry in askable:
            hid = entry["hpo_id"]
            if hid not in symptom_disease_map:
                symptom_disease_map[hid] = {
                    "hpo_id":               hid,
                    "symptom_name":         entry["symptom_name"],
                    "reason":               entry["reason"],
                    "differentiates_count": 0,
                    "disease_names":        [],
                }
            symptom_disease_map[hid]["differentiates_count"] += 1
            symptom_disease_map[hid]["disease_names"].append(ds.disease_name)

    ranked = sorted(
        symptom_disease_map.values(),
        key=lambda x: (-x["differentiates_count"], x["symptom_name"]),
    )
    return ranked
