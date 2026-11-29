"""Build the runtime ontology bundle in ``data/mondo/`` from ``data/hpo_data_final/``.

``data/hpo_data_final/`` is produced by ``scripts/build_hpo_data.py`` from the
raw HPO + MONDO dumps.  Runtime code (``nsiddx/hpo_loader.py``,
``nsiddx/symptom_extractor.py``) uses the compact, MONDO-keyed bundle in
``data/mondo/`` instead.

The script produces a local bundle only; no data is distributed with this
repository. Small count differences from the paper are possible because the
original converter was not retained.

Inputs (data/hpo_data_final/):
    id_to_symptom.json
    synonym_to_symptom_id.json
    mondo_to_symptoms.json
    mondo_id_to_label.json
    mondo_disease_to_id.json

Outputs (data/mondo/):
    symptom_catalog.json
    symptom_synonym_map.json
    disease_catalog.json          (labels + synonyms; no cross-references)
    disease_symptom_profiles.json
    synonym_to_disease.json
    kg_disease_to_id.json   (left untouched if already present)

Usage:
    uv run python scripts/build_mondo_bundle.py
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "data" / "hpo_data_final"
OUT_DIR = REPO_ROOT / "data" / "mondo"


def load(src_dir: Path, name: str):
    with open(src_dir / name, "r", encoding="utf-8") as handle:
        return json.load(handle)


def save(out_dir: Path, name: str, payload) -> None:
    path = out_dir / name
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
    print(f"  wrote {path}")


def hpo_ids(entries) -> list[str]:
    return [entry["hpo_id"] if isinstance(entry, dict) else entry for entry in entries]


def main(src_dir: Path = SRC_DIR, out_dir: Path = OUT_DIR) -> None:
    if not src_dir.exists():
        raise SystemExit(
            f"{src_dir} not found. Run `uv run python scripts/build_hpo_data.py` first."
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    print("Loading generated HPO data ...")
    id_to_symptom = load(src_dir, "id_to_symptom.json")
    synonym_to_hpo = load(src_dir, "synonym_to_symptom_id.json")
    mondo_profiles = load(src_dir, "mondo_to_symptoms.json")
    mondo_labels = load(src_dir, "mondo_id_to_label.json")
    name_to_mondo = load(src_dir, "mondo_disease_to_id.json")

    # ---------------------------------------------------------------- symptoms
    annotated = set()
    for profile in mondo_profiles.values():
        annotated.update(hpo_ids(profile.get("present", [])))
        annotated.update(hpo_ids(profile.get("absent", [])))

    synonyms_for = defaultdict(list)
    for synonym, hpo_id in synonym_to_hpo.items():
        synonyms_for[hpo_id].append(synonym)

    symptom_catalog = {}
    for hpo_id in sorted(annotated):
        label = id_to_symptom.get(hpo_id, hpo_id)
        synonyms = sorted(set(synonyms_for[hpo_id]) | {label.lower()})
        symptom_catalog[hpo_id] = {
            "hp_id": hpo_id,
            "label": label,
            "synonyms": synonyms,
        }

    symptom_synonym_map = {
        synonym: [hpo_id]
        for synonym, hpo_id in synonym_to_hpo.items()
        if hpo_id in annotated
    }

    # ---------------------------------------------------------------- diseases
    profiles = {}
    for mondo_id, profile in mondo_profiles.items():
        profiles[mondo_id] = {
            "label": profile.get("name") or mondo_labels.get(mondo_id, mondo_id),
            "present": hpo_ids(profile.get("present", [])),
            "absent": hpo_ids(profile.get("absent", [])),
        }

    names_for = defaultdict(list)
    for name, mondo_id in name_to_mondo.items():
        if mondo_id in profiles:
            names_for[mondo_id].append(name)

    # Cross-references (OMIM/Orphanet/UMLS/...) are intentionally omitted from
    # the runtime bundle: no runtime code uses them, and it keeps the local index
    # free of extra source-vocabulary content.
    disease_catalog = {
        mondo_id: {
            "id": mondo_id,
            "label": profile["label"],
            "synonyms": sorted(set(names_for.get(mondo_id, []))),
        }
        for mondo_id, profile in profiles.items()
    }

    synonym_to_disease = {
        name: [mondo_id]
        for name, mondo_id in name_to_mondo.items()
        if mondo_id in profiles
    }

    print(f"Writing {out_dir} ...")
    save(out_dir, "symptom_catalog.json", symptom_catalog)
    save(out_dir, "symptom_synonym_map.json", symptom_synonym_map)
    save(out_dir, "disease_catalog.json", disease_catalog)
    save(out_dir, "disease_symptom_profiles.json", profiles)
    save(out_dir, "synonym_to_disease.json", synonym_to_disease)

    kg_index = out_dir / "kg_disease_to_id.json"
    if kg_index.exists():
        print("  kept existing kg_disease_to_id.json")
    else:
        print("  kg_disease_to_id.json absent; run build_kg_disease_index.py")

    print(
        f"Done: {len(symptom_catalog):,} symptoms, "
        f"{len(profiles):,} disease profiles, "
        f"{len(synonym_to_disease):,} disease name variants."
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=SRC_DIR, help="Input data/hpo_data_final directory")
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="Output data/mondo directory")
    args = parser.parse_args()
    main(args.src, args.out)
