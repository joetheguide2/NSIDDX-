import matplotlib.pyplot as plt
import networkx as nx

# =============================================================================
# Graph Construction
# =============================================================================
G = nx.Graph()

# -- Nodes --
# Patient (yellow)
G.add_node("Patient", color="#FFFF00")

# Present symptoms (red) — split into left and right columns for vertical alignment
left_symptoms = [
    "dyspnea\n(HP:0002094)",
    "hilar lymphadenopathy\n(HP:0034388)",
    "mediastinal lymphadenopathy\n(HP:0100721)",
]

right_symptoms = [
    "pleural effusion\n(HP:0002202)",
    "subcutaneous nodule\n(HP:0001482)",
    "granuloma\n(HP:0032252)",
    "splenomegaly\n(HP:0001744)",
]

all_present = left_symptoms + right_symptoms
for s in all_present:
    G.add_node(s, color="#FF4444")

# Absent symptom (grey) — placed on the left
absent_symptom = "palpitations\n(HP:0001962)"
G.add_node(absent_symptom, color="#888888")

# Disease candidates (green)
sarcoidosis = "Sarcoidosis\n(ORPHA:797)"
granulomatosis = "Granulomatosis\nwith polyangiitis"
lung_tb = "Lung TB"
nhl = "NHL"
pulmonary_fungal = "Pulmonary fungal\ndisease"

G.add_node(sarcoidosis, color="#44AA44")
G.add_node(granulomatosis, color="#44AA44")
G.add_node(lung_tb, color="#44AA44")
G.add_node(nhl, color="#44AA44")
G.add_node(pulmonary_fungal, color="#44AA44")

# -- Edges --
# Patient → present symptoms (solid black, no label)
for s in all_present:
    G.add_edge("Patient", s, style="solid", color="black", label="")

# Patient → absent symptom (dashed grey, "denies")
# Only the patient has a denies edge to the absent symptom.
G.add_edge("Patient", absent_symptom, style="dashed", color="grey", label="denies")

# Sarcoidosis weighted connections (solid, with w= values)
weights_sarc = {
    "dyspnea\n(HP:0002094)": 3.739,
    "pleural effusion\n(HP:0002202)": 3.317,
    "subcutaneous nodule\n(HP:0001482)": 3.165,
    "mediastinal lymphadenopathy\n(HP:0100721)": 2.781,
}
for symptom, w in weights_sarc.items():
    G.add_edge(sarcoidosis, symptom, style="solid", color="black", label=f"w={w:.3f}")

# Note: NO edge from Sarcoidosis to the absent symptom (palpitations)

# Granulomatosis weighted connections
weights_gran = {
    "pleural effusion\n(HP:0002202)": 3.317,
    "subcutaneous nodule\n(HP:0001482)": 3.165,
}
for symptom, w in weights_gran.items():
    G.add_edge(
        granulomatosis, symptom, style="solid", color="black", label=f"w={w:.3f}"
    )

# Disconnected diseases (Lung TB, NHL, Pulmonary fungal) have no edges

# =============================================================================
# Clean bipartite‑like manual layout
# =============================================================================
pos = {
    # Patient – top centre
    "Patient": (0.50, 0.95),
    # Left vertical column of red symptoms (present) + grey absent
    "dyspnea\n(HP:0002094)": (0.15, 0.80),
    "hilar lymphadenopathy\n(HP:0034388)": (0.15, 0.65),
    "mediastinal lymphadenopathy\n(HP:0100721)": (0.15, 0.50),
    "palpitations\n(HP:0001962)": (0.15, 0.25),  # absent
    # Right vertical column of red symptoms
    "pleural effusion\n(HP:0002202)": (0.85, 0.80),
    "subcutaneous nodule\n(HP:0001482)": (0.85, 0.65),
    "granuloma\n(HP:0032252)": (0.85, 0.50),
    "splenomegaly\n(HP:0001744)": (0.85, 0.35),
    # Middle column – connected diseases (green)
    sarcoidosis: (0.50, 0.72),
    granulomatosis: (0.50, 0.58),
    # Bottom row – disconnected diseases (green)
    lung_tb: (0.25, 0.10),
    nhl: (0.50, 0.10),
    pulmonary_fungal: (0.75, 0.10),
}

# =============================================================================
# Drawing
# =============================================================================
fig, ax = plt.subplots(figsize=(3.5, 3.5))  # half‑page width for ACL paper

# Generous margins so nothing is clipped
ax.set_xlim(-0.05, 1.05)
ax.set_ylim(-0.05, 1.05)

node_colors = [G.nodes[n]["color"] for n in G.nodes]

nx.draw_networkx_nodes(
    G,
    pos,
    node_color=node_colors,
    node_size=2000,
    edgecolors="black",
    linewidths=1.5,
    ax=ax,
)

# Solid edges (patient–present, disease weight edges)
solid_edges = [(u, v) for u, v, d in G.edges(data=True) if d["style"] == "solid"]
nx.draw_networkx_edges(
    G, pos, edgelist=solid_edges, edge_color="black", style="solid", width=1.5, ax=ax
)

# Dashed edges (patient → absent symptom only)
dashed_edges = [(u, v) for u, v, d in G.edges(data=True) if d["style"] == "dashed"]
nx.draw_networkx_edges(
    G, pos, edgelist=dashed_edges, edge_color="grey", style="dashed", width=1.5, ax=ax
)

# Edge labels (weights and "denies") with white background
edge_labels = {(u, v): d["label"] for u, v, d in G.edges(data=True) if d["label"]}
nx.draw_networkx_edge_labels(
    G,
    pos,
    edge_labels=edge_labels,
    font_size=20,
    font_weight="bold",
    label_pos=0.5,
    bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="none", alpha=0.8),
    ax=ax,
)

# Node labels
nx.draw_networkx_labels(
    G, pos, font_size=14, font_weight="bold", font_family="sans-serif", ax=ax
)

ax.axis("off")
plt.tight_layout(pad=0.2)

# =============================================================================
# Save in all required formats & display
# =============================================================================
for fmt in ["png", "pdf", "svg", "eps"]:
    plt.savefig(f"graph.{fmt}", format=fmt, dpi=300, bbox_inches="tight")

plt.show()
