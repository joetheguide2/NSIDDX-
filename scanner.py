import json
import pickle
import re
import textwrap
from collections import defaultdict
from pathlib import Path

import faiss
import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer

HERE = Path(__file__).parent
FAISS_INDEX_PATH = HERE / "shareable" / "faiss_index" / "index.faiss"
FAISS_META_PATH = HERE / "shareable" / "faiss_index" / "index.pkl"
RAG_METADATA_PATH = HERE / "shareable" / "metadata.pkl"
MAPPING_PATH = HERE / "umls_to_mondo_mapping.json"
KG_PATH = HERE / "kg.feather"


class RareDiseaseScanner:
    def __init__(self, llm=None):
        self.llm = llm
        self._loaded = False

    def _load(self):
        if self._loaded:
            return
        print("[Scanner] Loading MedEmbed model on CPU...")
        self.model = SentenceTransformer("abhinand/MedEmbed-large-v0.1", device="cpu")
        print("[Scanner] Loading FAISS index...")
        self.faiss_index = faiss.read_index(str(FAISS_INDEX_PATH))
        with open(FAISS_META_PATH, "rb") as f:
            self.faiss_meta = pickle.load(f)
        print("[Scanner] Loading RAG metadata...")
        with open(RAG_METADATA_PATH, "rb") as f:
            rag_data = pickle.load(f)
        self.rag_texts = rag_data["texts"]
        self.rag_metadata = rag_data["metadata"]
        self.disease_to_chunks: dict[str, list[int]] = defaultdict(list)
        for i, meta in enumerate(self.rag_metadata):
            disease = meta.get("disease", "").strip().lower()
            if disease:
                self.disease_to_chunks[disease].append(i)
        print("[Scanner] Loading UMLS->MONDO mapping...")
        with open(MAPPING_PATH) as f:
            self.umls_to_mondo = json.load(f)
        print("[Scanner] Loading kg.feather...")
        self.kg = pd.read_feather(str(KG_PATH))
        self._build_pheno_parent_child()
        self._build_disease_symptoms_index()
        self._build_disease_drugs_index()
        self._loaded = True
        print("[Scanner] All data loaded successfully.")

    def _build_pheno_parent_child(self):
        pp = self.kg[self.kg["relation"] == "phenotype_phenotype"]
        self.pheno_parent_child: dict[str, str] = {}
        for _, row in pp.iterrows():
            child = str(row["y_name"]).strip().lower()
            parent = str(row["x_name"]).strip().lower()
            self.pheno_parent_child[child] = parent

    def _build_disease_symptoms_index(self):
        pheno = self.kg[self.kg["relation"] == "disease_phenotype_positive"]
        self.disease_symptoms: dict[str, set[str]] = {}
        for mondo_id, group in pheno.groupby("x_id"):
            raw_symptoms = set(str(s).strip() for s in group["y_name"].tolist())
            self.disease_symptoms[mondo_id] = self._dedup_symptoms(raw_symptoms)

    def _dedup_symptoms(self, symptoms: set[str]) -> set[str]:
        lower_map = {s.lower(): s for s in symptoms}
        keep = set()
        for s_lower, s_orig in lower_map.items():
            if s_lower in self.pheno_parent_child:
                parent_lower = self.pheno_parent_child[s_lower]
                if parent_lower in lower_map:
                    continue
            keep.add(s_orig)
        return keep

    def _build_disease_drugs_index(self):
        drug_relations = ["indication", "contraindication", "drug_effect", "off-label use"]
        drug_rows = self.kg[self.kg["relation"].isin(drug_relations)]
        self._disease_name_to_drugs: dict[str, list[dict]] = defaultdict(list)
        for _, row in drug_rows.iterrows():
            disease_name = str(row["y_name"]).strip().lower()
            drug_name = str(row["x_name"]).strip()
            relation = str(row["relation"]).strip()
            self._disease_name_to_drugs[disease_name].append(
                {"drug": drug_name, "relation": relation}
            )

    def _get_mondo_id(self, umls_cui: str) -> str | None:
        return self.umls_to_mondo.get(umls_cui)

    def _get_symptoms_for_mondo(self, mondo_id: str) -> set[str]:
        if mondo_id in self.disease_symptoms:
            return self.disease_symptoms[mondo_id]
        if "_" in mondo_id:
            parts = mondo_id.split("_")
            all_symptoms = set()
            for part in parts:
                if part in self.disease_symptoms:
                    all_symptoms.update(self.disease_symptoms[part])
            return all_symptoms
        return set()

    def retrieve(self, case_summary: str, top_k: int = 8) -> list[dict]:
        embedding = self.model.encode([case_summary], normalize_embeddings=True).astype("float32")
        distances, indices = self.faiss_index.search(embedding, top_k)
        disease_scores: dict[str, dict] = {}
        for idx, dist in zip(indices[0], distances[0]):
            if idx < 0 or idx >= len(self.rag_metadata):
                continue
            meta = self.rag_metadata[idx]
            disease = meta.get("disease", "").strip()
            umls = meta.get("umls", "").strip()
            if not disease:
                continue
            key = disease.lower()
            similarity = float(1.0 - dist)
            if key not in disease_scores or similarity > disease_scores[key]["score"]:
                disease_scores[key] = {
                    "disease": disease,
                    "umls": umls,
                    "score": similarity,
                    "chunk_indices": [],
                    "evidence_snippets": [],
                }
            disease_scores[key]["chunk_indices"].append(int(idx))
        for info in disease_scores.values():
            snippets = []
            for ci in info["chunk_indices"][:2]:
                text = self.rag_texts[ci]
                snippets.append(text[:300] + "..." if len(text) > 300 else text)
            info["evidence_snippets"] = snippets
        sorted_list = sorted(disease_scores.values(), key=lambda x: x["score"], reverse=True)
        return sorted_list[:top_k]

    def scan(self, case_summary: str, patient_symptoms: list[str]) -> dict:
        self._load()
        matches = self.retrieve(case_summary)
        results = []
        for match in matches:
            disease_name = match["disease"]
            umls_cui = match["umls"]
            mondo_id = self._get_mondo_id(umls_cui)
            disease_symptoms = self._get_symptoms_for_mondo(mondo_id) if mondo_id else set()
            patient_symptom_set = {s.lower().strip() for s in patient_symptoms}
            disease_symptom_lower = {s.lower().strip() for s in disease_symptoms}
            matching = [s for s in disease_symptoms if s.lower().strip() in patient_symptom_set]
            overlap_score = len(matching) / len(disease_symptoms) if disease_symptoms else 0.0
            if self.llm:
                judgment = self._llm_judge(case_summary, patient_symptoms, disease_name, disease_symptoms, match["evidence_snippets"])
            else:
                judgment = {"judgment": "uncertain", "reasoning": "LLM judge not configured"}
            missing = [s for s in disease_symptoms if s.lower().strip() not in patient_symptom_set]
            drugs = self._get_drugs_for_disease(disease_name)
            results.append({
                "disease_name": disease_name,
                "umls_cui": umls_cui,
                "mondo_id": mondo_id or "",
                "confidence": round(match["score"], 3),
                "llm_judgment": judgment["judgment"],
                "llm_reasoning": judgment["reasoning"],
                "symptom_overlap_score": round(overlap_score, 3),
                "matching_symptoms": matching[:10],
                "missing_symptoms": {"askable": missing[:10], "diagnostic_tests": []},
                "relevant_treatments": drugs.get("indications", [])[:5],
                "contraindicated_treatments": drugs.get("contraindications", [])[:5],
                "rag_evidence_snippets": match["evidence_snippets"],
            })
        results.sort(key=lambda x: x["confidence"], reverse=True)
        plausible_count = sum(1 for m in results if m["llm_judgment"] == "plausible")
        uncertain_count = sum(1 for m in results if m["llm_judgment"] == "uncertain")
        if plausible_count > 0:
            scan_summary = f"Rare disease scan identified {plausible_count} potential match(es) worth considering"
            if uncertain_count > 0:
                scan_summary += f", plus {uncertain_count} uncertain match(es)"
            scan_summary += "."
        else:
            scan_summary = "Rare disease scan found no strong matches. No rare disease flags at this time."
        return {
            "rare_disease_matches": results,
            "scan_summary": scan_summary,
            "plausible_count": plausible_count,
            "uncertain_count": uncertain_count,
        }

    def _llm_judge(self, case_summary, patient_symptoms, disease_name, disease_symptoms, evidence_snippets):
        from llm_client import simple_prompt
        symptom_list = "\n".join(f"- {s}" for s in sorted(disease_symptoms)[:30])
        evidence = "\n\n".join(f"Snippet {i+1}: {s}" for i, s in enumerate(evidence_snippets))
        patient_symptom_list = "\n".join(f"- {s}" for s in patient_symptoms) if patient_symptoms else "None provided."
        system_prompt = textwrap.dedent("""\
            You are a clinical reasoning assistant evaluating whether a rare disease
            is a plausible consideration for a doctor to flag. This is NOT a diagnosis.
            Evaluate based on: 1. Symptom overlap 2. Clinical plausibility 3. Pattern match.
            Output ONLY a JSON object with:
            - "judgment": one of "plausible", "implausible", "uncertain"
            - "reasoning": brief 1-2 sentence explanation
            Default to "implausible" unless there is genuine clinical overlap.
        """)
        user_prompt = textwrap.dedent(f"""\
            PATIENT CASE SUMMARY: {case_summary}
            PATIENT SYMPTOMS: {patient_symptom_list}
            RARE DISEASE: {disease_name}
            DISEASE SYMPTOMS: {symptom_list}
            RAG EVIDENCE: {evidence}
            Is this rare disease a plausible consideration for the doctor to flag?
        """)
        try:
            content = simple_prompt(system_prompt, user_prompt, max_tokens=512)
            content = re.sub(r"^```json\s*", "", content.strip())
            content = re.sub(r"\s*```$", "", content)
            result = json.loads(content)
            return {"judgment": result.get("judgment", "uncertain"), "reasoning": result.get("reasoning", "")}
        except Exception as e:
            return {"judgment": "uncertain", "reasoning": f"LLM judge failed: {e}"}

    def _get_drugs_for_disease(self, disease_name: str) -> dict:
        drugs = self._disease_name_to_drugs.get(disease_name.lower(), [])
        indications = [d["drug"] for d in drugs if d["relation"] == "indication"]
        contraindications = [d["drug"] for d in drugs if d["relation"] == "contraindication"]
        return {"indications": indications, "contraindications": contraindications}


scanner = RareDiseaseScanner()
