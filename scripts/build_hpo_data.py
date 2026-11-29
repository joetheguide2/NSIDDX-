"""
Build data/hpo_data_final/ from the raw ontology dumps in data/raw/.

Inputs (all local, no downloads; run scripts/fetch_sources.sh first):
    data/raw/hp.obo         — HPO symptom names and synonyms
    data/raw/mondo.owl      — MONDO disease definitions, cross-refs, synonyms
    data/raw/phenotype.hpoa — disease-to-phenotype annotations

Outputs to data/hpo_data_final/:
    id_to_symptom.json          — {HP:ID -> canonical name}
    synonym_to_symptom_id.json  — {lowercased surface form -> HP:ID}
    disease_to_symptoms.json    — {disease_id -> {name, present[], absent[]}}
    symptom_to_diseases.json    — {HP:ID -> {symptom_name, present_in[], absent_in[]}}
    id_to_disease.json          — {disease_id -> canonical name}
    disease_name_to_id.json     — {lowercased name variant -> disease_id}
    annotations.tsv             — flat TSV of phenotype.hpoa (P-aspect rows)
    mondo_disease_to_id.json    — {lowercased name/synonym -> MONDO:ID}
    mondo_xref_to_id.json       — {OMIM:XXXXX -> MONDO:ID, ORPHA:XXXXX -> MONDO:ID}
    build_meta.json             — counts, sources, timestamp
"""

import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import pandas as pd


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "data", "raw")
OUT_DIR = os.path.join(REPO_ROOT, "data", "hpo_data_final")

OBO_PATH   = os.path.join(SRC_DIR, "hp.obo")
OWL_PATH   = os.path.join(SRC_DIR, "mondo.owl")
HPOA_PATH  = os.path.join(SRC_DIR, "phenotype.hpoa")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _save(obj, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    print(f"  Saved  {path}  ({os.path.getsize(path) / 1_048_576:.2f} MB)")
    return obj


def _load_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------------------
# Step 1 — Parse hp.obo
# Returns:
#   id_to_symptom      { HP:xxx -> canonical name }
#   synonym_to_id      { lowercased surface form -> HP:xxx }
# ---------------------------------------------------------------------------
def parse_obo(content: str) -> tuple[dict, dict]:
    id_to_symptom  = {}
    synonym_to_id  = {}

    current_id   = None
    current_name = None

    for line in content.splitlines():
        line = line.strip()

        if line == "[Term]":
            current_id   = None
            current_name = None

        elif line.startswith("id: HP:"):
            current_id = line.split("id: ", 1)[1].strip()

        elif line.startswith("name: ") and current_id:
            current_name = line.split("name: ", 1)[1].strip()
            id_to_symptom[current_id] = current_name
            key = current_name.lower()
            if key not in synonym_to_id:
                synonym_to_id[key] = current_id

        elif line.startswith("synonym: ") and current_id:
            m = re.match(r'synonym: "([^"]+)"', line)
            if m:
                syn = m.group(1).strip()
                key = syn.lower()
                if key not in synonym_to_id:
                    synonym_to_id[key] = current_id

    return id_to_symptom, synonym_to_id


# ---------------------------------------------------------------------------
# Step 2 — Parse mondo.owl
# Returns:
#   mondo_disease_to_id    { lowercased name/synonym -> MONDO:ID }
#   mondo_xref_to_id       { OMIM:XXXXX -> MONDO:ID, ORPHA:XXXXX -> MONDO:ID }
# ---------------------------------------------------------------------------
def parse_mondo_owl(path: str) -> tuple[dict, dict]:
    ns = {
        "rdf":      "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        "owl":      "http://www.w3.org/2002/07/owl#",
        "rdfs":     "http://www.w3.org/2000/01/rdf-schema#",
        "obo":      "http://purl.obolibrary.org/obo/",
        "oboInOwl": "http://www.geneontology.org/formats/oboInOwl#",
    }

    tree = ET.parse(path)
    root = tree.getroot()

    mondo_disease_to_id = {}
    mondo_xref_to_id = {}

    for cls in root.findall(".//owl:Class", ns):
        about = cls.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about", "")
        if "MONDO_" not in about:
            continue

        mono_id = about.split("/")[-1].replace("_", ":")

        label_el = cls.find("rdfs:label", ns)
        if label_el is None or not label_el.text:
            continue
        canonical = label_el.text.strip()

        # Register canonical name
        key = canonical.lower()
        if key not in mondo_disease_to_id:
            mondo_disease_to_id[key] = mono_id

        # Register synonyms (exact, related, narrow, broad)
        syn_tags = (
            "oboInOwl:hasExactSynonym",
            "oboInOwl:hasRelatedSynonym",
            "oboInOwl:hasNarrowSynonym",
            "oboInOwl:hasBroadSynonym",
        )
        for tag in syn_tags:
            for syn_el in cls.findall(tag, ns):
                if syn_el.text:
                    skey = syn_el.text.strip().lower()
                    if skey not in mondo_disease_to_id:
                        mondo_disease_to_id[skey] = mono_id

        # Register cross-references (OMIM, ORPHA)
        for xref_el in cls.findall("oboInOwl:hasDbXref", ns):
            if xref_el.text:
                xval = xref_el.text.strip()
                if xval.startswith("OMIM:") or xval.startswith("Orphanet:"):
                    # Normalize Orphanet -> ORPHA
                    if xval.startswith("Orphanet:"):
                        xval = "ORPHA:" + xval[len("Orphanet:"):]
                    if xval not in mondo_xref_to_id:
                        mondo_xref_to_id[xval] = mono_id

    # Also build MONDO ID -> canonical label (proper casing)
    mondo_id_to_label = {}
    for cls in root.findall(".//owl:Class", ns):
        about = cls.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about", "")
        if "MONDO_" not in about:
            continue
        mono_id = about.split("/")[-1].replace("_", ":")
        label_el = cls.find("rdfs:label", ns)
        if label_el is not None and label_el.text:
            mondo_id_to_label[mono_id] = label_el.text.strip()

    return mondo_disease_to_id, mondo_xref_to_id, mondo_id_to_label


# ---------------------------------------------------------------------------
# Step 3 — Parse phenotype.hpoa
# Returns:
#   df — pandas DataFrame with columns: disease_id, disease_name, qualifier, hpo_id
# ---------------------------------------------------------------------------
def parse_hpoa(content: str) -> pd.DataFrame:
    clean = "\n".join(l for l in content.splitlines() if not l.startswith("#"))
    df = pd.read_csv(pd.io.common.StringIO(clean), sep="\t", low_memory=False)

    df.columns = df.columns.str.lower().str.replace("_", "", regex=False)

    col = {}
    col["id"]     = "databaseid"  if "databaseid"  in df.columns else df.columns[0]
    col["name"]   = "diseasename" if "diseasename"  in df.columns else (
                    "dbname"      if "dbname"        in df.columns else df.columns[1])
    col["qual"]   = "qualifier"   if "qualifier"    in df.columns else df.columns[2]
    col["hpo"]    = "hpoid"       if "hpoid"        in df.columns else df.columns[3]
    col["aspect"] = "aspect"      if "aspect"       in df.columns else df.columns[10]

    df = df[df[col["aspect"]].str.upper() == "P"].copy()

    df = df.rename(columns={
        col["id"]:   "disease_id",
        col["name"]: "disease_name",
        col["qual"]: "qualifier",
        col["hpo"]:  "hpo_id",
    })

    df["qualifier"] = df["qualifier"].fillna("").str.strip().str.upper()

    return df[["disease_id", "disease_name", "qualifier", "hpo_id"]]


# ---------------------------------------------------------------------------
# Step 4 — Build all HPO annotation structures
# ---------------------------------------------------------------------------
def build_annotation_structures(df: pd.DataFrame, id_to_symptom: dict):
    """
    Returns:
        id_to_disease          { disease_id -> canonical name }
        disease_name_to_id     { lowercased name variant -> disease_id }
        disease_to_symptoms    { disease_id -> { name, present[], absent[] } }
        symptom_to_diseases    { hpo_id -> { symptom_name, present_in[], absent_in[] } }
        cleaning_report        { duplicates_removed, absent_only_symptoms }
    """

    id_to_disease      = {}
    disease_name_to_id = {}

    for row in df[["disease_id", "disease_name"]].itertuples(index=False):
        d_id   = row.disease_id
        d_name = row.disease_name

        if d_id not in id_to_disease:
            id_to_disease[d_id] = d_name

        key = d_name.lower().strip()
        if key not in disease_name_to_id:
            disease_name_to_id[key] = d_id

    disease_to_symptoms = {}
    duplicates_removed  = 0

    for row in df.itertuples(index=False):
        d_id   = row.disease_id
        hpo_id = row.hpo_id
        s_name = id_to_symptom.get(hpo_id, "Unknown Label")
        bucket = "absent" if row.qualifier == "NOT" else "present"

        if d_id not in disease_to_symptoms:
            disease_to_symptoms[d_id] = {
                "name":          id_to_disease[d_id],
                "present":       [],
                "absent":        [],
                "_seen_present": set(),
                "_seen_absent":  set(),
            }

        seen_key = f"_seen_{bucket}"
        if hpo_id in disease_to_symptoms[d_id][seen_key]:
            duplicates_removed += 1
            continue

        disease_to_symptoms[d_id][seen_key].add(hpo_id)
        disease_to_symptoms[d_id][bucket].append(
            {"hpo_id": hpo_id, "symptom_name": s_name}
        )

    for payload in disease_to_symptoms.values():
        del payload["_seen_present"]
        del payload["_seen_absent"]

    symptom_to_diseases = {}

    for d_id, payload in disease_to_symptoms.items():
        for entry in payload["present"]:
            hid = entry["hpo_id"]
            if hid not in symptom_to_diseases:
                symptom_to_diseases[hid] = {
                    "symptom_name": entry["symptom_name"],
                    "present_in":   [],
                    "absent_in":    [],
                }
            symptom_to_diseases[hid]["present_in"].append(d_id)

        for entry in payload["absent"]:
            hid = entry["hpo_id"]
            if hid not in symptom_to_diseases:
                symptom_to_diseases[hid] = {
                    "symptom_name": entry["symptom_name"],
                    "present_in":   [],
                    "absent_in":    [],
                }
            symptom_to_diseases[hid]["absent_in"].append(d_id)

    absent_only = []
    for hid, payload in symptom_to_diseases.items():
        if len(payload["present_in"]) == 0:
            payload["absent_only"] = True
            absent_only.append(hid)

    cleaning_report = {
        "duplicate_hpo_entries_removed":  duplicates_removed,
        "absent_only_symptoms_flagged":   len(absent_only),
        "absent_only_hpo_ids":            absent_only,
        "disease_name_variants_captured": len(disease_name_to_id) - len(id_to_disease),
    }

    return (
        id_to_disease,
        disease_name_to_id,
        disease_to_symptoms,
        symptom_to_diseases,
        cleaning_report,
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def rebuild():
    os.makedirs(OUT_DIR, exist_ok=True)

    # -- Step 1: Parse hp.obo --
    print("Step 1/4  Parsing hp.obo ...")
    obo_content = _load_text(OBO_PATH)
    id_to_symptom, synonym_to_id = parse_obo(obo_content)
    print(f"          {len(id_to_symptom):,} HPO canonical terms")
    print(f"          {len(synonym_to_id):,} total surface forms (canonical + synonyms)")

    # -- Step 2: Parse mondo.owl --
    print("Step 2/4  Parsing mondo.owl ...")
    mondo_disease_to_id, mondo_xref_to_id, mondo_id_to_label = parse_mondo_owl(OWL_PATH)
    print(f"          {len(mondo_disease_to_id):,} name/synonym -> MONDO entries")
    print(f"          {len(mondo_xref_to_id):,} OMIM/ORPHA -> MONDO xrefs")
    print(f"          {len(mondo_id_to_label):,} MONDO ID -> canonical labels")

    # -- Step 3: Parse phenotype.hpoa --
    print("Step 3/4  Parsing phenotype.hpoa ...")
    hpoa_content = _load_text(HPOA_PATH)
    df = parse_hpoa(hpoa_content)
    print(f"          {len(df):,} phenotypic annotation rows (P aspect)")

    # -- Step 4: Build annotation structures --
    print("Step 4/4  Building HPO annotation structures ...")
    (
        id_to_disease,
        disease_name_to_id,
        disease_to_symptoms,
        symptom_to_diseases,
        cleaning_report,
    ) = build_annotation_structures(df, id_to_symptom)

    print(f"          Diseases                        : {len(id_to_disease):>8,}")
    print(f"          Disease name variants           : {len(disease_name_to_id):>8,}")
    print(f"          Disease profiles                : {len(disease_to_symptoms):>8,}")
    print(f"          Symptom reverse-index entries   : {len(symptom_to_diseases):>8,}")
    print(f"          Duplicates removed              : {cleaning_report['duplicate_hpo_entries_removed']:>8,}")

    # -- Save --
    print("\nSaving files ...")
    _save(id_to_symptom,       os.path.join(OUT_DIR, "id_to_symptom.json"))
    _save(synonym_to_id,       os.path.join(OUT_DIR, "synonym_to_symptom_id.json"))
    _save(id_to_disease,       os.path.join(OUT_DIR, "id_to_disease.json"))
    _save(disease_name_to_id,  os.path.join(OUT_DIR, "disease_name_to_id.json"))
    _save(disease_to_symptoms, os.path.join(OUT_DIR, "disease_to_symptoms.json"))
    _save(symptom_to_diseases, os.path.join(OUT_DIR, "symptom_to_diseases.json"))
    _save(mondo_disease_to_id, os.path.join(OUT_DIR, "mondo_disease_to_id.json"))
    _save(mondo_xref_to_id,    os.path.join(OUT_DIR, "mondo_xref_to_id.json"))

    # -- Step 5: Build MONDO-keyed profiles (merged only) --
    print("Step 5/5  Building MONDO merged disease profiles ...")
    from collections import defaultdict

    # Group xrefs by MONDO ID
    mondo_to_hpo = defaultdict(list)
    for hpo_id, mondo_id in mondo_xref_to_id.items():
        mondo_to_hpo[mondo_id].append(hpo_id)

    # Keep all MONDO IDs that have at least one HPO profile
    mondo_to_symptoms = {}
    for m_id, hpo_ids in mondo_to_hpo.items():
        hpo_ids_in_hpoa = [h for h in hpo_ids if h in disease_to_symptoms]
        if len(hpo_ids_in_hpoa) < 1:
            continue
        merged = {"name": "", "present": [], "absent": [],
                  "_seen_present": set(), "_seen_absent": set()}
        for hpo_id in hpo_ids_in_hpoa:
            p = disease_to_symptoms[hpo_id]
            if not merged["name"]:
                merged["name"] = p["name"]
            for entry in p["present"]:
                hid = entry["hpo_id"]
                if hid not in merged["_seen_present"]:
                    merged["_seen_present"].add(hid)
                    merged["present"].append(entry)
            for entry in p["absent"]:
                hid = entry["hpo_id"]
                if hid not in merged["_seen_absent"]:
                    merged["_seen_absent"].add(hid)
                    merged["absent"].append(entry)
        del merged["_seen_present"]
        del merged["_seen_absent"]
        mondo_to_symptoms[m_id] = merged

    # Override labels with profile names for merged profiles
    for m_id, prof in mondo_to_symptoms.items():
        mondo_id_to_label[m_id] = prof["name"]

    print(f"          MONDO merged profiles        : {len(mondo_to_symptoms):>8,}")
    print(f"          MONDO ID -> label entries     : {len(mondo_id_to_label):>8,}")

    _save(mondo_to_symptoms, os.path.join(OUT_DIR, "mondo_to_symptoms.json"))
    _save(mondo_id_to_label, os.path.join(OUT_DIR, "mondo_id_to_label.json"))

    tsv_path = os.path.join(OUT_DIR, "annotations.tsv")
    df.to_csv(tsv_path, sep="\t", index=False)
    print(f"  Saved  {tsv_path}  ({os.path.getsize(tsv_path) / 1_048_576:.2f} MB)")

    meta = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources": {
            "hp.obo":         os.path.abspath(OBO_PATH),
            "mondo.owl":      os.path.abspath(OWL_PATH),
            "phenotype.hpoa": os.path.abspath(HPOA_PATH),
        },
        "counts": {
            "hpo_canonical_terms":           len(id_to_symptom),
            "hpo_surface_forms":             len(synonym_to_id),
            "diseases":                      len(id_to_disease),
            "disease_name_variants":         len(disease_name_to_id),
            "annotation_rows":               len(df),
            "symptoms_indexed":              len(symptom_to_diseases),
            "mondo_name_synonym_entries":    len(mondo_disease_to_id),
            "mondo_xref_entries":            len(mondo_xref_to_id),
            "mondo_disease_profiles":        len(mondo_to_symptoms),
            "mondo_id_label_entries":        len(mondo_id_to_label),
        },
        "cleaning": cleaning_report,
        "license_notes": {
            "hp.obo":         "CC BY 4.0 — HPO Consortium",
            "mondo.owl":      "CC BY 4.0 — Monarch Initiative",
            "phenotype.hpoa": (
                "Mixed: OMIM entries require separate OMIM license for redistribution. "
                "Orphanet entries CC BY 4.0. DECIPHER entries open access. "
                "Filter annotations.tsv by disease_id prefix (ORPHA:) for "
                "Orphanet-only redistribution."
            ),
        },
    }
    _save(meta, os.path.join(OUT_DIR, "build_meta.json"))

    # -- Summary --
    print("\n" + "=" * 56)
    print("  HPO data rebuild complete")
    print(f"  HPO canonical terms               : {len(id_to_symptom):>8,}")
    print(f"  HPO surface forms (+ synonyms)    : {len(synonym_to_id):>8,}")
    print(f"  Diseases (canonical)              : {len(id_to_disease):>8,}")
    print(f"  Disease name variants             : {len(disease_name_to_id):>8,}")
    print(f"  Disease profiles (deduped)        : {len(disease_to_symptoms):>8,}")
    print(f"  Symptom reverse-index entries     : {len(symptom_to_diseases):>8,}")
    print(f"  MONDO name/synonym entries        : {len(mondo_disease_to_id):>8,}")
    print(f"  MONDO OMIM/ORPHA xrefs            : {len(mondo_xref_to_id):>8,}")
    print(f"  MONDO disease profiles (deduped)  : {len(mondo_to_symptoms):>8,}")
    print(f"  MONDO ID -> label entries         : {len(mondo_id_to_label):>8,}")
    print(f"  Duplicate HPO entries removed     : {cleaning_report['duplicate_hpo_entries_removed']:>8,}")
    print(f"  Output directory                  : {os.path.abspath(OUT_DIR)}")
    print("=" * 56)

    return (
        id_to_symptom,
        synonym_to_id,
        id_to_disease,
        disease_name_to_id,
        disease_to_symptoms,
        symptom_to_diseases,
        mondo_disease_to_id,
        mondo_xref_to_id,
        mondo_to_symptoms,
        mondo_id_to_label,
    )


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    rebuild()
