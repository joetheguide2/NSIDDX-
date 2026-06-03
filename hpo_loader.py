"""
hpo_loader.py — Phase 1
=======================
Singleton loader for all HPO cleaned data structures.
Import `hpo` from this module in any other file.

Usage:
    from hpo_loader import hpo
    hpo_id  = hpo.resolve_symptom("epilepsy")        # -> "HP:0001250"
    name    = hpo.symptom_name("HP:0001250")          # -> "Seizure"
    disease = hpo.resolve_disease("brugada syndrome") # -> "ORPHA:130"
    profile = hpo.disease_profile("ORPHA:130")        # -> {name, present[], absent[]}
    askable = hpo.askable_symptoms("ORPHA:130", confirmed_hpo_ids)
    score   = hpo.hybrid_score(patient_set, disease_id)
"""

import json
from pathlib import Path

_DATA_DIR = Path(__file__).parent / "hpo_data_final"

_EXTRA_ALIASES: dict[str, str] = {
    "muscle aches":       "HP:0003326",
    "body aches":         "HP:0003326",
    "feeling tired":      "HP:0012378",
    "low energy":         "HP:0012378",
    "high fever":         "HP:0001945",
    "low grade fever":    "HP:0001945",
    "temperature":        "HP:0001945",
    "loose stools":       "HP:0002014",
    "blurry vision":      "HP:0000622",
    "painful urination":  "HP:0100518",
    "hard stools":        "HP:0002019",
    "pins and needles":   "HP:0003401",
    "blacked out":        "HP:0007185",
    "lost consciousness": "HP:0007185",
    "disoriented":        "HP:0001289",
    "forgetful":          "HP:0002354",
    "can't focus":        "HP:0031987",
    "speech problems":    "HP:0002167",
    "balance problems":   "HP:0002141",
    "unsteady":           "HP:0002141",
    "dizzy":              "HP:0002321",
    "shaking":            "HP:0001337",
    "stiffness":          "HP:0003552",
    "loss of taste":      "HP:0041051",
    "fits":               "HP:0001250",
}


HPO_NON_PHENOTYPE_IDS: frozenset[str] = frozenset({
    # Frequency / temporal
    "HP:0040279", "HP:0040280", "HP:0040281", "HP:0040282",
    "HP:0040283", "HP:0040284", "HP:0040285",
    "HP:0031796", "HP:0031797",
    "HP:0025153",   # Transient
    # Onset / course
    "HP:0012823", "HP:0011009", "HP:0011010", "HP:0003674",
    "HP:0003577", "HP:0003593", "HP:0003621",
    "HP:0003584", "HP:0003587",
    "HP:0003676",   # Progressive
    "HP:0003680",   # Nonprogressive
    "HP:0011011",
    # Severity
    "HP:0012824",   # Severity
    "HP:0012825",   # Mild
    "HP:0012826",   # Moderate
    "HP:0012828",   # Severe
    # Laterality
    "HP:0012831",   # Laterality
    "HP:0012832",   # Bilateral
    "HP:0012833",   # Unilateral
    # Distribution
    "HP:0012837",   # Generalized
    "HP:0012838",   # Localized
    "HP:0030650",   # Focal
    "HP:0020034",   # Diffuse
    # Mode of inheritance
    "HP:0000005", "HP:0000006", "HP:0000007",
    "HP:0001417", "HP:0001419", "HP:0001423", "HP:0001427",
    "HP:0001428", "HP:0001450",
    # Other
    "HP:0032316", "HP:0003743", "HP:0025297",
})


def _load(fname: str):
    with open(_DATA_DIR / fname, "r", encoding="utf-8") as f:
        return json.load(f)


class HPOData:
    def __init__(self):
        print("[HPOLoader] Loading HPO data...", flush=True)

        self._id_to_symptom        = _load("id_to_symptom.json")
        self._synonym_to_id        = _load("synonym_to_symptom_id.json")
        self._id_to_disease        = _load("id_to_disease.json")
        self._disease_name_to_id   = _load("disease_name_to_id.json")
        self._disease_to_symptoms  = _load("disease_to_symptoms.json")
        self._symptom_to_diseases  = _load("symptom_to_diseases.json")

        for alias, hpo_id in _EXTRA_ALIASES.items():
            key = alias.lower()
            if key not in self._synonym_to_id:
                self._synonym_to_id[key] = hpo_id

        self._name_to_id = {
            name.lower(): hid
            for hid, name in self._id_to_symptom.items()
        }

        self._kg_disease_to_id: dict[str, str] = {}
        kg_path = _DATA_DIR / "kg_disease_to_id.json"
        if kg_path.exists():
            self._kg_disease_to_id = _load("kg_disease_to_id.json")

        self._kg_id_to_name: dict[str, str] = {}
        for kname, kxid in self._kg_disease_to_id.items():
            if kxid not in self._kg_id_to_name:
                self._kg_id_to_name[kxid] = kname

        # MONDO name/synonym index (for resolution)
        self._mondo_name_to_id: dict[str, str] = {}
        mondo_path = _DATA_DIR / "mondo_disease_to_id.json"
        if mondo_path.exists():
            self._mondo_name_to_id = _load("mondo_disease_to_id.json")

        # MONDO-keyed disease profiles and ID -> label
        self._mondo_to_symptoms: dict[str, dict] = {}
        self._mondo_id_to_label: dict[str, str] = {}
        mprof_path = _DATA_DIR / "mondo_to_symptoms.json"
        mlabel_path = _DATA_DIR / "mondo_id_to_label.json"
        if mprof_path.exists():
            self._mondo_to_symptoms = _load("mondo_to_symptoms.json")
        if mlabel_path.exists():
            self._mondo_id_to_label = _load("mondo_id_to_label.json")

        kg_count = len(self._kg_disease_to_id)
        kg_suffix = f", {kg_count:,} KG diseases" if kg_count else ""
        mondo_count = len(self._mondo_name_to_id)
        mondo_suffix = f", {mondo_count:,} MONDO synonyms" if mondo_count else ""
        mondo_prof_count = len(self._mondo_to_symptoms)
        mondo_prof_suffix = f", {mondo_prof_count:,} MONDO profiles" if mondo_prof_count else ""
        print(
            f"[HPOLoader] Ready — "
            f"{len(self._id_to_symptom):,} symptoms, "
            f"{len(self._synonym_to_id):,} surface forms, "
            f"{len(self._id_to_disease):,} diseases."
            f"{kg_suffix}{mondo_suffix}{mondo_prof_suffix}"
        )

    # ------------------------------------------------------------------
    # Symptom lookups
    # ------------------------------------------------------------------

    def resolve_symptom(self, surface_form: str) -> str | None:
        return self._synonym_to_id.get(surface_form.lower().strip())

    def resolve_symptom_from_kg(self, kg_name: str) -> str | None:
        return self._name_to_id.get(kg_name.lower().strip())

    def symptom_name(self, hpo_id: str) -> str:
        return self._id_to_symptom.get(hpo_id, hpo_id)

    def symptoms_to_ids(self, surface_forms: list[str]) -> set[str]:
        result = set()
        for sf in surface_forms:
            hid = self.resolve_symptom(sf)
            if hid:
                result.add(hid)
        return result

    def kg_symptoms_to_ids(self, kg_names: list[str]) -> set[str]:
        result = set()
        for name in kg_names:
            hid = self.resolve_symptom_from_kg(name)
            if hid:
                result.add(hid)
        return result

    # ------------------------------------------------------------------
    # Disease resolution — exact + substring only
    # ------------------------------------------------------------------

    def resolve_disease(self, name: str) -> str | None:
        """
        Disease name string -> disease ID (OMIM/ORPHA/DECIPHER or MONDO).

        Priority:
          1. Exact HPO name match (most reliable)
          2. Substring HPO: query is partial match of known HPO name
          3. Exact MONDO name/synonym (reliable synonym coverage)
          4. Substring MONDO: query is partial match of MONDO name
        """
        key = name.lower().strip()

        # 1. Exact HPO name match
        if key in self._disease_name_to_id:
            return self._disease_name_to_id[key]

        # 2. Substring in HPO disease names
        # Prefer key is substring of disease name (query is partial match).
        # Fall back to disease name is substring of key only if name >= 4 chars.
        candidates = []
        for dname, did in self._disease_name_to_id.items():
            if key in dname:
                candidates.append((dname, did))
        if not candidates:
            for dname, did in self._disease_name_to_id.items():
                if len(dname) >= 4 and dname in key:
                    candidates.append((dname, did))
        if candidates:
            candidates.sort(key=lambda x: len(x[0]))
            return candidates[0][1]

        # 3. Exact MONDO name/synonym match
        if self._mondo_name_to_id:
            mondo_id = self._mondo_name_to_id.get(key)
            if mondo_id:
                return mondo_id

        # 4. Substring in MONDO names
        if self._mondo_name_to_id:
            mondo_candidates = []
            for mname, m_id in self._mondo_name_to_id.items():
                if key in mname:
                    mondo_candidates.append((mname, m_id))
            if not mondo_candidates:
                for mname, m_id in self._mondo_name_to_id.items():
                    if len(mname) >= 4 and mname in key:
                        mondo_candidates.append((mname, m_id))
            if mondo_candidates:
                mondo_candidates.sort(key=lambda x: len(x[0]))
                return mondo_candidates[0][1]

        return None

    def resolve_disease_kg(self, name: str) -> str | None:
        """
        PrimeKG disease name -> PrimeKG x_id.

        Resolution: exact match, then substring. No semantic matching.
        """
        if not self._kg_disease_to_id:
            return None

        key = name.lower().strip()

        if key in self._kg_disease_to_id:
            return self._kg_disease_to_id[key]

        candidates = []
        for kg_name, xid in self._kg_disease_to_id.items():
            if key in kg_name:
                candidates.append((kg_name, xid))
        if not candidates:
            for kg_name, xid in self._kg_disease_to_id.items():
                if len(kg_name) >= 4 and kg_name in key:
                    candidates.append((kg_name, xid))
        if candidates:
            candidates.sort(key=lambda x: len(x[0]))
            return candidates[0][1]

        return None

    def kg_disease_name(self, xid: str) -> str | None:
        return self._kg_id_to_name.get(xid)

    def resolve_disease_all(self, name: str, top_n: int = 5) -> list[tuple[str, str]]:
        key = name.lower().strip()
        results = []
        if key in self._disease_name_to_id:
            results.append((key, self._disease_name_to_id[key]))
        if self._mondo_name_to_id and key in self._mondo_name_to_id:
            results.append((key, self._mondo_name_to_id[key]))
        for dname, did in self._disease_name_to_id.items():
            if dname != key and key in dname:
                results.append((dname, did))
            if len(results) >= top_n:
                break
        return results

    def disease_name(self, disease_id: str) -> str:
        name = self._id_to_disease.get(disease_id)
        if name:
            return name
        prof = self._mondo_to_symptoms.get(disease_id)
        if prof:
            return prof["name"]
        return self._mondo_id_to_label.get(disease_id, disease_id)

    def disease_profile(self, disease_id: str) -> dict | None:
        return (self._disease_to_symptoms.get(disease_id)
                or self._mondo_to_symptoms.get(disease_id))

    def disease_present_ids(self, disease_id: str) -> set[str]:
        profile = self.disease_profile(disease_id)
        if not profile:
            return set()
        return {e["hpo_id"] for e in profile["present"]}

    def disease_absent_ids(self, disease_id: str) -> set[str]:
        profile = self.disease_profile(disease_id)
        if not profile:
            return set()
        return {e["hpo_id"] for e in profile["absent"]}

    # ------------------------------------------------------------------
    # Askable symptoms
    # ------------------------------------------------------------------

    def askable_symptoms(
        self,
        disease_id: str,
        confirmed_hpo_ids: set[str],
        top_n: int = 8,
    ) -> list[dict]:
        profile = self._disease_to_symptoms.get(disease_id)
        if not profile:
            return []

        results = []

        for entry in profile["present"]:
            hid = entry["hpo_id"]
            if hid not in confirmed_hpo_ids:
                sd = self._symptom_to_diseases.get(hid, {})
                specificity = len(sd.get("present_in", []))
                results.append({
                    "hpo_id":       hid,
                    "symptom_name": entry["symptom_name"],
                    "reason":       "confirm_present",
                    "specificity":  specificity,
                })

        for entry in profile["absent"]:
            hid = entry["hpo_id"]
            if hid not in confirmed_hpo_ids:
                results.append({
                    "hpo_id":       hid,
                    "symptom_name": entry["symptom_name"],
                    "reason":       "confirm_absent",
                    "specificity":  0,
                })

        results.sort(key=lambda x: x["specificity"])
        return results[:top_n]

    # ------------------------------------------------------------------
    # Scoring helpers
    # ------------------------------------------------------------------

    def hybrid_score(
        self,
        patient_hpo_ids: set[str],
        disease_id: str,
    ) -> dict:
        B = self.disease_present_ids(disease_id)
        A = patient_hpo_ids

        if not A or not B:
            return {
                "score": 0.0, "inclusion": 0.0, "jaccard": 0.0,
                "intersection_ids": [], "intersection_names": [],
                "a_size": len(A), "b_size": len(B),
            }

        intersection = A & B
        union        = A | B
        inclusion    = len(intersection) / len(A)
        jaccard      = len(intersection) / len(union)
        score        = round(0.5 * inclusion + 0.5 * jaccard, 4)

        return {
            "score":              score,
            "inclusion":          round(inclusion, 4),
            "jaccard":            round(jaccard, 4),
            "intersection_ids":   sorted(intersection),
            "intersection_names": [self.symptom_name(h) for h in sorted(intersection)],
            "a_size":             len(A),
            "b_size":             len(B),
        }


hpo = HPOData()
