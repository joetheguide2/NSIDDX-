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

HERE = Path(__file__).parent
HPO_DIR = HERE / "hpo_data_final"

class ClinicalGraphEngine:
    def __init__(self):
        # Handle fallback paths dynamically if data is at root or subdirectory
        for base_path in [HPO_DIR, HERE]:
            if (base_path / "id_to_symptom.json").exists():
                with open(base_path / "id_to_symptom.json", "r") as f:
                    self.id_to_symptom = json.load(f)
                with open(base_path / "id_to_disease.json", "r") as f:
                    self.id_to_disease = json.load(f)
                return

        # Safe defaults if directories are restructured
        self.id_to_symptom = {}
        self.id_to_disease = {}

    def generate_mermaid(self, extracted_payload: dict, candidate_ddx: list) -> str:
        """
        Builds the clinical knowledge network graph based on PrimeKG mapping paths,
        outputs standard Mermaid markdown code blocks, and compiles a Matplotlib render pass.
        """
        G = nx.DiGraph()
        safe_id = lambda r_id: r_id.replace(":", "_").replace("-", "_")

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
        for d_id in candidate_ddx:
            d_name = self.id_to_disease.get(d_id, f"Disease {d_id}")
            G.add_node(d_id, name=d_name, type="ddx_candidate")
            color_map[d_id] = "#4caf50"
            labels[d_id] = d_name
            for s in extracted_payload.get("presenting_symptoms", {}).get("present", []):
                G.add_edge(d_id, s["id"], label="explains")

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
