"""
graph_engine.py — Phase 2 (With PrimeKG Structural Rendering & Image Compilation)
================================================================================
Assembles a unified NetworkX visualization architecture from clinical data feeds
and maps physical interaction models natively to a local PNG via Matplotlib.
"""

import json
from pathlib import Path
import networkx as nx
import matplotlib.pyplot as plt

from nsiddx.paths import HPO_DERIVED_DIR, KG_PATH, MONDO_DIR

HPO_DIR = HPO_DERIVED_DIR


class ClinicalGraphEngine:
    def __init__(self):
        # Prefer the generated hpo_data_final/ maps.  If they have not been
        # built, fall back to the runtime MONDO bundle.
        if (HPO_DIR / "id_to_symptom.json").exists():
            with open(HPO_DIR / "id_to_symptom.json", "r") as f:
                self.id_to_symptom = json.load(f)
            with open(HPO_DIR / "id_to_disease.json", "r") as f:
                self.id_to_disease = json.load(f)
        else:
            try:
                with open(MONDO_DIR / "symptom_catalog.json", "r") as f:
                    symptoms = json.load(f)
                with open(MONDO_DIR / "disease_catalog.json", "r") as f:
                    diseases = json.load(f)
                self.id_to_symptom = {sid: entry["label"] for sid, entry in symptoms.items()}
                self.id_to_disease = {did: entry["label"] for did, entry in diseases.items()}
            except FileNotFoundError:
                # No data is distributed; graph rendering degrades to names
                # supplied by the caller until a runtime bundle is built.
                self.id_to_symptom = {}
                self.id_to_disease = {}

        # Load kg.feather for edge weighting
        self.primekg_df = None
        for path in [KG_PATH, Path.cwd() / "kg.feather"]:
            if path.exists():
                try:
                    import pandas as pd
                    print(f"[GraphEngine: Loading binary dataset from {path.resolve()}...]")
                    self.primekg_df = pd.read_feather(path)
                    print(f"[GraphEngine: Successfully loaded {len(self.primekg_df)} knowledge edges]")
                    break
                except Exception as e:
                    print(f"[Warning: GraphEngine failed loading feather data at {path}: {e}]")

        # Load KG disease name -> x_id mapping for disease-disease edges
        self._kg_name_to_id: dict[str, str] = {}
        self._kg_id_to_name: dict[str, str] = {}
        kg_id_path = MONDO_DIR / "kg_disease_to_id.json"
        if kg_id_path.exists():
            with open(kg_id_path, "r") as f:
                self._kg_name_to_id = json.load(f)
            self._kg_id_to_name = {v: k for k, v in self._kg_name_to_id.items()}

    def generate_mermaid(self, extracted_payload: dict, candidate_ddx: list) -> str:
        """
        Builds the clinical knowledge network graph based on PrimeKG mapping paths,
        outputs standard Mermaid markdown code blocks, and compiles a Matplotlib render pass.
        """
        import re
        G = nx.DiGraph()
        self.G = G
        safe_id = lambda r_id: re.sub(r'[^a-zA-Z0-9_]', '_', r_id.replace(":", "_").replace("-", "_"))

        color_map = {}
        labels = {}

        # Center Node Configuration
        G.add_node("Patient", name="PATIENT CENTRIC NODE", type="core")
        color_map["Patient"] = "#ff9800"
        labels["Patient"] = "Patient"

        # 1. Inject active presentation symptoms
        for s in extracted_payload.get("presenting_symptoms", {}).get("present", []):
            G.add_node(s["id"], name=s["name"], type="present_symptom")
            color_map[s["id"]] = "#f44336"
            labels[s["id"]] = f"{s['name']}\n({s['id']})"
            G.add_edge("Patient", s["id"], label="presents")

        for s in extracted_payload.get("presenting_symptoms", {}).get("absent", []):
            G.add_node(s["id"], name=s["name"], type="absent_symptom")
            color_map[s["id"]] = "#b0bec5"
            labels[s["id"]] = f"🚫 {s['name']}"
            G.add_edge("Patient", s["id"], label="denies")

        # 2. Inject Past Medical History
        for p in extracted_payload.get("past_medical_history", {}).get("present", []):
            G.add_node(p["id"], name=p["name"], type="pmh_present")
            color_map[p["id"]] = "#2196f3"
            labels[p["id"]] = f"PMH: {p['name']}"
            G.add_edge("Patient", p["id"], label="has_history")

        # 3. Inject Family Lineage Records
        for f in extracted_payload.get("family_history", []):
            if f.get("status") == "present":
                fid = f"FHX_{f['id']}"
                G.add_node(fid, name=f"Family Hx: {f['name']}", type="family_history")
                color_map[fid] = "#9c27b0"
                labels[fid] = f"Family Hx:\n{f['name']}"
                G.add_edge(fid, "Patient", label=f"manifest in {f.get('relative', 'relative')}")

        # 4. Integrate PrimeKG-resolved relationships between extracted terms
        for edge in extracted_payload.get("primekg_resolved_edges", []):
            if G.has_node(edge["source"]) and G.has_node(edge["target"]):
                G.add_edge(edge["source"], edge["target"], label=edge["relation"])

        # 5. Connect active candidate differential options to symptoms they explain
        # Pre-build PrimeKG lookup structures for fast O(1) query matching inside rendering loops
        if not hasattr(self, "_kg_lookup_built") or not self._kg_lookup_built:
            if self.primekg_df is not None:
                import pandas as pd
                print("[GraphEngine] Pre-indexing PrimeKG edges for fast weighting...")
                pheno_df = self.primekg_df[self.primekg_df["relation"] == "disease_phenotype_positive"]
                
                self._disease_symptom_edges = set()
                for _, row in pheno_df.iterrows():
                    d_name_kg = str(row["x_name"]).strip().lower()
                    y_id = str(row["y_id"]).strip()
                    self._disease_symptom_edges.add((d_name_kg, y_id))
                
                self._symptom_disease_counts = pheno_df["y_id"].value_counts().to_dict()
                self._total_diseases_in_kg = pheno_df["x_id"].nunique()
                self._kg_lookup_built = True

        for entry in candidate_ddx:
            if isinstance(entry, tuple):
                d_id, d_display_name = entry
            else:
                d_id, d_display_name = entry, entry
            if not d_id or str(d_id).strip() == "":
                continue
            d_name = self.id_to_disease.get(d_id, self._kg_id_to_name.get(d_id, d_display_name))
            G.add_node(d_id, name=d_name, type="ddx_candidate")
            color_map[d_id] = "#4caf50"
            labels[d_id] = d_name
            d_name_lower = d_name.lower().strip()
            
            from nsiddx.hpo_loader import hpo as hpo_instance
            hpo_present_ids = hpo_instance.disease_present_ids(d_id) if hpo_instance.disease_profile(d_id) else set()

            for s in extracted_payload.get("presenting_symptoms", {}).get("present", []):
                s_id = s["id"]
                s_id_clean = str(int(s_id[3:])) if s_id.startswith("HP:") else s_id
                
                # Check PrimeKG
                in_primekg = False
                if hasattr(self, "_disease_symptom_edges"):
                    in_primekg = (d_name_lower, s_id_clean) in self._disease_symptom_edges
                
                # Check HPO
                in_hpo = s_id in hpo_present_ids
                
                # Only add explanations edge if there's a link in PrimeKG or HPO
                if in_primekg or in_hpo:
                    if in_primekg:
                        # Pull weight based on statistical prevalence/likelihood ratio
                        symptom_count = self._symptom_disease_counts.get(s_id_clean, 1)
                        import math
                        weight = round(math.log10(self._total_diseases_in_kg / symptom_count) + 1.0, 3)
                        lbl = f"explains\n(w={weight})"
                    else:
                        # Present in HPO but not PrimeKG: assign a standard weight
                        weight = 1.0
                        lbl = "explains\n(hpo)"
                    
                    G.add_edge(d_id, s["id"], label=lbl, weight=weight)

        # 6. Disease-disease edges from PrimeKG
        if self.primekg_df is not None and len(candidate_ddx) >= 2:
            # Build set of x_ids for candidates — look up by name if needed
            candidate_xids: set[str] = set()
            candidate_node_map: dict[str, str] = {}  # x_id -> node_id
            for entry in candidate_ddx:
                if isinstance(entry, tuple):
                    d_id, d_display_name = entry
                else:
                    d_id, d_display_name = entry, entry
                if not d_id or str(d_id).strip() == "":
                    continue

                # If d_id is already a numeric x_id, use it directly
                if d_id.isdigit():
                    candidate_xids.add(d_id)
                    candidate_node_map[d_id] = d_id
                    continue

                # Try KG name lookup using the original display name
                name_for_lookup = d_display_name.lower().strip()
                if name_for_lookup in self._kg_name_to_id:
                    xid = self._kg_name_to_id[name_for_lookup]
                    candidate_xids.add(xid)
                    candidate_node_map[xid] = d_id

                # Also try the raw d_id string
                qid = self._kg_name_to_id.get(d_id.lower().strip())
                if qid:
                    candidate_xids.add(qid)
                    candidate_node_map[qid] = d_id

            if len(candidate_xids) >= 2:
                dd_edges = self.primekg_df[self.primekg_df["relation"] == "disease_disease"]
                for _, row in dd_edges.iterrows():
                    x_id = str(row["x_id"]).strip()
                    y_id = str(row["y_id"]).strip()
                    if x_id in candidate_xids and y_id in candidate_xids:
                        x_node = candidate_node_map.get(x_id, x_id)
                        y_node = candidate_node_map.get(y_id, y_id)
                        if G.has_node(x_node) and G.has_node(y_node):
                            G.add_edge(x_node, y_node, label="disease_disease")

        # --- PART A: MERMAID OUTPUT COMPILATION USING HEX ESCAPED BACKTICKS ---
        mm_lines = ["\x60\x60\x60mermaid", "graph TD", '    Patient(("PATIENT CENTRIC NODE"))']

        for node, data in G.nodes(data=True):
            if node == "Patient":
                continue
            mm_lines.append(f'    {safe_id(node)}["{data.get("name", node)} ({node})"]')

        for u, v, d in G.edges(data=True):
            mm_lines.append(f'    {safe_id(u)} -->|{d.get("label", "linked_to")}| {safe_id(v)}')

        mm_lines.extend([
            "    classDef present_symptom fill:#f44336,stroke:#b71c1c,stroke-width:2px,color:#fff;",
            "    classDef absent_symptom fill:#e0e0e0,stroke:#9e9e9e,stroke-width:1px,color:#757575,stroke-dasharray: 5 5;",
            "    classDef pmh_present fill:#2196f3,stroke:#0d47a1,stroke-width:2px,color:#fff;",
            "    classDef family_history fill:#9c27b0,stroke:#4a148c,stroke-width:2px,color:#fff;",
            "    classDef ddx_candidate fill:#4caf50,stroke:#1b5e20,stroke-width:3px,color:#fff;"
        ])

        for node, data in G.nodes(data=True):
            if "type" in data:
                mm_lines.append(f"    class {safe_id(node)} {data['type']};")

        mm_lines.append("\x60\x60\x60")
        mermaid_code = "\n".join(mm_lines)

        # --- PART B: NATIVE MATPLOTLIB IMAGE RENDER ---
        try:
            plt.figure(figsize=(14, 11))
            node_colors = [color_map.get(node, "#90a4ae") for node in G.nodes()]

            # Layout configuration calculation engine
            pos = nx.spring_layout(G, k=1.4, seed=42)

            nx.draw_networkx_nodes(G, pos, node_color=node_colors, node_size=2000, alpha=0.95)
            nx.draw_networkx_edges(G, pos, arrowstyle="->", arrowsize=15, edge_color="#37474f", width=1.5)
            nx.draw_networkx_labels(G, pos, labels=labels, font_size=8, font_weight="bold")

            edge_labels = nx.get_edge_attributes(G, "label")
            nx.draw_networkx_edge_labels(G, pos, edge_labels=edge_labels, font_size=7, font_color="#004d40")

            plt.title("NSIDDx Phenotypic Graph Network (PrimeKG Resolved)", fontsize=14, fontweight="bold")
            plt.axis("off")
            plt.tight_layout()

            # Flash the interactive window directly on screen
            plt.show()
            plt.close()
            print("\n[Visual Generation Layer: Displayed interactive graph window]")
        except Exception as e:
            print(f"\n[Warning: Matplotlib rendering interface failed: {e}]")

        return mermaid_code

graph_engine = ClinicalGraphEngine()
