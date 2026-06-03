import json
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent.parent
HPO_DIR = HERE / "hpo_data_final"


class HpoLookup:
    def __init__(self):
        self._loaded = False
        self._name_to_id: dict[str, str] = {}
        self._id_to_disease: dict[str, str] = {}
        self._disease_to_symptoms: dict[str, dict] = {}
        self._id_to_symptom: dict[str, str] = {}
        self._synonym_to_id: dict[str, str] = {}

    def _load(self):
        if self._loaded:
            return
        with open(HPO_DIR / "disease_name_to_id.json") as f:
            self._name_to_id = json.load(f)
        with open(HPO_DIR / "id_to_disease.json") as f:
            self._id_to_disease = json.load(f)
        with open(HPO_DIR / "disease_to_symptoms.json") as f:
            self._disease_to_symptoms = json.load(f)
        with open(HPO_DIR / "id_to_symptom.json") as f:
            self._id_to_symptom = json.load(f)
        with open(HPO_DIR / "synonym_to_symptom_id.json") as f:
            self._synonym_to_id = json.load(f)
        self._loaded = True

    def _load_mondo(self):
        if hasattr(self, "_mondo_loaded") and self._mondo_loaded:
            return
        mondo_path = HPO_DIR / "mondo_disease_to_id.json"
        xref_path = HPO_DIR / "mondo_xref_to_id.json"
        self._mondo_name_to_id: dict[str, str] = {}
        self._mondo_xref_to_id: dict[str, str] = {}
        if mondo_path.exists():
            with open(mondo_path) as f:
                self._mondo_name_to_id = json.load(f)
        if xref_path.exists():
            with open(xref_path) as f:
                self._mondo_xref_to_id = json.load(f)
        self._mondo_loaded = True

    def find_disease(self, name: str) -> Optional[dict]:
        self._load()
        lowered = name.strip().lower()
        did = self._name_to_id.get(lowered)
        if did:
            info = self._disease_to_symptoms.get(did)
            if info:
                return {"id": did, "name": info["name"], "present": info.get("present", []), "absent": info.get("absent", [])}
        # MONDO fallback: exact MONDO name -> bridge via xref
        self._load_mondo()
        mondo_id = self._mondo_name_to_id.get(lowered)
        if mondo_id and self._mondo_xref_to_id:
            for hpo_id, m_id in self._mondo_xref_to_id.items():
                if m_id == mondo_id and hpo_id in self._id_to_disease:
                    info = self._disease_to_symptoms.get(hpo_id)
                    if info:
                        return {"id": hpo_id, "name": info["name"], "present": info.get("present", []), "absent": info.get("absent", [])}
        return None

    def normalize_symptoms(self, terms: list[str]) -> set[str]:
        self._load()
        canonical = set()
        for term in terms:
            t = term.strip().lower()
            hp_id = self._synonym_to_id.get(t)
            if hp_id:
                canon_name = self._id_to_symptom.get(hp_id)
                if canon_name:
                    canonical.add(canon_name)
            else:
                canonical.add(t)
        return canonical

    def get_canonical_symptom_set(self, name: str) -> Optional[tuple[set[str], set[str]]]:
        result = self.find_disease(name)
        if not result:
            return None
        present = {s["symptom_name"] for s in result["present"]}
        absent = {s["symptom_name"] for s in result["absent"]}
        return (present, absent)


hpo = HpoLookup()
