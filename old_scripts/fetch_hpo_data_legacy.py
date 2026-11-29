"""
HPO Cleaned Dataset Builder
=============================
Fetches and saves the following structures to ./hpo_cleaned_data/:

    id_to_symptom.json       — { "HP:0001234": "canonical name", ... }
                               One entry per HPO ID. Canonical name only.

    synonym_to_symptom_id.json — { "epilepsy": "HP:0001250", "fits": "HP:0001250", ... }
                               All surface forms (canonical + all OBO synonyms) lowercased
                               → HPO ID. This is what MedSpacy lookups should use.

    id_to_disease.json       — { "OMIM:123456": "canonical name", ... }
                               One entry per disease ID. Canonical = first name seen in HPOA.

    disease_name_to_id.json  — { "parkinson disease 15, autosomal recessive": "OMIM:260300",
                                 "parkinson disease 15, autosomal recessive early-onset": "OMIM:260300", ... }
                               All name variants (lowercased) → disease ID.
                               Covers the 42 OMIM IDs that have multiple name strings in HPOA.

    disease_to_symptoms.json — {
                                 "OMIM:123456": {
                                   "name": "canonical name",
                                   "present": [{"hpo_id": "HP:...", "symptom_name": "..."}],
                                   "absent":  [{"hpo_id": "HP:...", "symptom_name": "..."}]
                                 }, ...
                               }
                               Deduplicated: same HPO ID cannot appear twice in the same
                               present or absent list for the same disease.

    symptom_to_diseases.json — {
                                 "HP:0001234": {
                                   "symptom_name": "...",
                                   "present_in":  ["OMIM:123456", ...],
                                   "absent_in":   ["OMIM:999999", ...],
                                   "absent_only": true   ← only on the 11 absent-only terms
                                 }, ...
                               }

    annotations.tsv          — flat TSV of all raw phenotypic rows (for inspection/filtering)
    build_meta.json          — counts, cleaning report, timestamp

Cleaning applied:
    1. Duplicate HPO entries within a disease's present/absent lists removed.
       Root cause: same annotation appears under multiple evidence codes or
       biocuration entries in HPOA. Dedup keys on (disease_id, hpo_id, bucket).
    2. Absent-only symptom terms flagged with "absent_only": true.
    3. All synonym and name-variant mappings built so MedSpacy surface forms
       always resolve to a canonical ID regardless of which term variant was
       extracted from clinical text.

Sources
-------
    hp.obo         — CC BY 4.0  (HPO Consortium)
    phenotype.hpoa — mixed: OMIM (contact OMIM for redistribution),
                             Orphanet (CC BY 4.0),
                             DECIPHER (open access)
"""

import io
import json
import os
import re
import urllib.request
from datetime import datetime, timezone

import pandas as pd


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
OUTPUT_DIR = "./hpo_cleaned_data"
OBO_URL    = "http://purl.obolibrary.org/obo/hp.obo"
HPOA_URL   = "http://purl.obolibrary.org/obo/hp/hpoa/phenotype.hpoa"
HEADERS    = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req) as r:
        return r.read().decode("utf-8")


def _save(obj, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    print(f"  Saved  {path}  ({os.path.getsize(path) / 1_048_576:.2f} MB)")


# ---------------------------------------------------------------------------
# Step 1 — Parse hp.obo
# Returns:
#   id_to_symptom      { HP:xxx -> canonical name }
#   synonym_to_id      { lowercased surface form -> HP:xxx }
#                      includes canonical name + all EXACT/BROAD/RELATED/NARROW synonyms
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
            # Canonical name is also a valid surface form
            synonym_to_id[current_name.lower()] = current_id

        elif line.startswith("synonym: ") and current_id:
            # OBO synonym format:  synonym: "Surface Form" SCOPE [source]
            # SCOPE is one of: EXACT, BROAD, NARROW, RELATED
            # We include all scopes — MedSpacy may surface any of them from
            # clinical text, and the scoring layer works on HPO IDs not names.
            m = re.match(r'synonym: "([^"]+)"', line)
            if m:
                syn = m.group(1).strip()
                # Only register if not already claimed by another ID
                # (rare, but some surface forms are shared across deprecated terms)
                key = syn.lower()
                if key not in synonym_to_id:
                    synonym_to_id[key] = current_id

    return id_to_symptom, synonym_to_id


# ---------------------------------------------------------------------------
# Step 2 — Parse phenotype.hpoa → normalised DataFrame
# ---------------------------------------------------------------------------
def parse_hpoa(content: str) -> pd.DataFrame:
    clean = "\n".join(l for l in content.splitlines() if not l.startswith("#"))
    df = pd.read_csv(io.StringIO(clean), sep="\t", low_memory=False)

    # Normalise column names: lowercase, strip underscores
    df.columns = df.columns.str.lower().str.replace("_", "", regex=False)

    # Resolve column names that differ between HPOA format versions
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
# Step 3 — Build all output structures
# ---------------------------------------------------------------------------
def build_structures(df: pd.DataFrame, id_to_symptom: dict):
    """
    Returns:
        id_to_disease          { disease_id -> canonical name }
        disease_name_to_id     { lowercased name variant -> disease_id }
        disease_to_symptoms    { disease_id -> { name, present[], absent[] } }
        symptom_to_diseases    { hpo_id -> { symptom_name, present_in[], absent_in[] } }
        cleaning_report        { duplicates_removed, absent_only_symptoms }
    """

    # --- id_to_disease + disease_name_to_id ---
    # id_to_disease: first name encountered per ID becomes canonical
    # disease_name_to_id: every name variant (lowercased) maps back to the ID
    id_to_disease      = {}
    disease_name_to_id = {}

    for row in df[["disease_id", "disease_name"]].itertuples(index=False):
        d_id   = row.disease_id
        d_name = row.disease_name

        if d_id not in id_to_disease:
            id_to_disease[d_id] = d_name          # first seen = canonical

        # Register every variant regardless of which is canonical
        key = d_name.lower().strip()
        if key not in disease_name_to_id:
            disease_name_to_id[key] = d_id

    # --- disease_to_symptoms (with deduplication) ---
    # Dedup key: (disease_id, hpo_id, bucket)
    # Root cause of duplicates: same annotation row appears under multiple
    # evidence codes or biocuration entries in the upstream HPOA file.
    # Keeping duplicates would inflate |A ∩ B| in the hybrid support score.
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

    # Strip temporary tracking sets
    for payload in disease_to_symptoms.values():
        del payload["_seen_present"]
        del payload["_seen_absent"]

    # --- symptom_to_diseases (reverse index) ---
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

    # Flag absent-only terms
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
def build_hpo_cleaned_data():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # -- Fetch --
    print("Step 1/5  Downloading hp.obo ...")
    obo_content = _fetch(OBO_URL)

    print("Step 2/5  Downloading phenotype.hpoa ...")
    hpoa_content = _fetch(HPOA_URL)

    # -- Parse --
    print("Step 3/5  Parsing OBO terms and synonyms ...")
    id_to_symptom, synonym_to_id = parse_obo(obo_content)
    print(f"          {len(id_to_symptom):,} HPO canonical terms")
    print(f"          {len(synonym_to_id):,} total surface forms (canonical + synonyms)")
    print(f"          {len(synonym_to_id) - len(id_to_symptom):,} synonym entries added")

    print("Step 4/5  Parsing HPOA annotations ...")
    df = parse_hpoa(hpoa_content)
    print(f"          {len(df):,} phenotypic annotation rows")

    # -- Build --
    print("Step 5/5  Building and cleaning structures ...")
    (
        id_to_disease,
        disease_name_to_id,
        disease_to_symptoms,
        symptom_to_diseases,
        cleaning_report,
    ) = build_structures(df, id_to_symptom)

    print(f"          Duplicates removed           : {cleaning_report['duplicate_hpo_entries_removed']}")
    print(f"          Absent-only symptoms flagged : {cleaning_report['absent_only_symptoms_flagged']}")
    print(f"          Disease name variants added  : {cleaning_report['disease_name_variants_captured']}")

    # -- Save --
    print("\nSaving files ...")
    _save(id_to_symptom,       f"{OUTPUT_DIR}/id_to_symptom.json")
    _save(synonym_to_id,       f"{OUTPUT_DIR}/synonym_to_symptom_id.json")
    _save(id_to_disease,       f"{OUTPUT_DIR}/id_to_disease.json")
    _save(disease_name_to_id,  f"{OUTPUT_DIR}/disease_name_to_id.json")
    _save(disease_to_symptoms, f"{OUTPUT_DIR}/disease_to_symptoms.json")
    _save(symptom_to_diseases, f"{OUTPUT_DIR}/symptom_to_diseases.json")

    tsv_path = f"{OUTPUT_DIR}/annotations.tsv"
    df.to_csv(tsv_path, sep="\t", index=False)
    print(f"  Saved  {tsv_path}  ({os.path.getsize(tsv_path) / 1_048_576:.2f} MB)")

    meta = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources": {
            "hp.obo":         OBO_URL,
            "phenotype.hpoa": HPOA_URL,
        },
        "counts": {
            "hpo_canonical_terms":      len(id_to_symptom),
            "hpo_surface_forms":        len(synonym_to_id),
            "diseases":                 len(id_to_disease),
            "disease_name_variants":    len(disease_name_to_id),
            "annotation_rows":          len(df),
            "symptoms_indexed":         len(symptom_to_diseases),
        },
        "cleaning": cleaning_report,
        "license_notes": {
            "hp.obo": "CC BY 4.0 — HPO Consortium",
            "phenotype.hpoa": (
                "Mixed: OMIM entries require separate OMIM license for redistribution. "
                "Orphanet entries CC BY 4.0. DECIPHER entries open access. "
                "Filter annotations.tsv by disease_id prefix (ORPHA:) for "
                "Orphanet-only redistribution."
            ),
        },
    }
    _save(meta, f"{OUTPUT_DIR}/build_meta.json")

    # -- Summary --
    print("\n" + "=" * 56)
    print("  HPO cleaned dataset build complete")
    print(f"  HPO canonical terms               : {len(id_to_symptom):>8,}")
    print(f"  HPO surface forms (+ synonyms)    : {len(synonym_to_id):>8,}")
    print(f"  Diseases (canonical)              : {len(id_to_disease):>8,}")
    print(f"  Disease name variants             : {len(disease_name_to_id):>8,}")
    print(f"  Disease profiles (deduped)        : {len(disease_to_symptoms):>8,}")
    print(f"  Symptom reverse-index entries     : {len(symptom_to_diseases):>8,}")
    print(f"  Duplicate HPO entries removed     : {cleaning_report['duplicate_hpo_entries_removed']:>8,}")
    print(f"  Output directory                  : {os.path.abspath(OUTPUT_DIR)}")
    print("=" * 56)

    return (
        id_to_symptom,
        synonym_to_id,
        id_to_disease,
        disease_name_to_id,
        disease_to_symptoms,
        symptom_to_diseases,
    )


# ---------------------------------------------------------------------------
# Loading helper — use this in your LangGraph nodes
# ---------------------------------------------------------------------------
def load_hpo_cleaned_data(data_dir: str = OUTPUT_DIR):
    """
    Loads all six structures from disk.
    Call this once at startup; pass the dicts into your graph state or
    node closures. Do not re-fetch on every graph execution.

    Returns:
        id_to_symptom, synonym_to_symptom_id,
        id_to_disease, disease_name_to_id,
        disease_to_symptoms, symptom_to_diseases
    """
    def _load(fname):
        with open(os.path.join(data_dir, fname), "r", encoding="utf-8") as f:
            return json.load(f)

    return (
        _load("id_to_symptom.json"),
        _load("synonym_to_symptom_id.json"),
        _load("id_to_disease.json"),
        _load("disease_name_to_id.json"),
        _load("disease_to_symptoms.json"),
        _load("symptom_to_diseases.json"),
    )


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    build_hpo_cleaned_data()
