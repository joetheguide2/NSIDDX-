import sys
import matplotlib
# Use a non-interactive backend for headless test runs to prevent blocking
matplotlib.use("Agg")

from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent.parent.parent / "Documents/dev/research/CLI-ddx-tool"))

from graph_engine import graph_engine

# Mock payload (symptoms & history)
payload = {
    "presenting_symptoms": {
        "present": [{"id": "HP:0001279", "name": "Syncope"}, {"id": "HP:0001649", "name": "Tachycardia"}],
        "absent": [{"id": "HP:0001945", "name": "Fever"}]
    },
    "past_medical_history": {
        "present": [],
        "absent": []
    },
    "family_history": [],
    "primekg_resolved_edges": []
}

# Candidate ddx (Brugada Syndrome is ORPHA:130)
candidates = ["ORPHA:130"]

print("Generating graph...")
# This will call generate_mermaid and also perform the matplotlib draw (saved internally, doesn't show GUI since we set backend to Agg)
mermaid_code = graph_engine.generate_mermaid(payload, candidates)

print("\nExposing edges and weights in G:")
G = graph_engine.G
for u, v, data in G.edges(data=True):
    print(f"Edge {u} -> {v}: label='{data.get('label')}', weight={data.get('weight')}")
