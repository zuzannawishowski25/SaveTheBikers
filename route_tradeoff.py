# Slide 16: how much longer is the safer route, and how much risk does it avoid?
# Run from the repo folder after risk_model.ipynb has written cache/edge_risk.csv.
import random
import networkx as nx, osmnx as ox, pandas as pd

G = ox.load_graphml("manhattan_bike.graphml")
r = pd.read_csv("cache/edge_risk.csv").set_index(["u", "v", "key"])
for u, v, k, d in G.edges(keys=True, data=True):
    d["length"] = float(d["length"])
    d["risk"], d["risk_night"] = (float(r.at[(u, v, k), c]) if (u, v, k) in r.index else 0.0 for c in ("risk", "risk_night"))

# 200 random trips between 1.5 and 8 km, same trips for every setting
rng, nodes, pairs = random.Random(42), list(G.nodes), []
while len(pairs) < 200:
    a, b = rng.sample(nodes, 2)
    try:
        if 1500 <= nx.shortest_path_length(G, a, b, weight="length") <= 8000:
            pairs.append((a, b))
    except nx.NetworkXNoPath:
        pass

def route(a, b, lam, col):
    # same cost as the app: length x (1 + lambda x risk); parallel edges -> cheapest one
    w = lambda u, v, d: min(e["length"] * (1 + lam * e[col]) for e in d.values())
    path = nx.shortest_path(G, a, b, weight=w)
    edges = [min(G[u][v].values(), key=lambda e: e["length"] * (1 + lam * e[col])) for u, v in zip(path[:-1], path[1:])]
    km = sum(e["length"] for e in edges)
    return km, sum(e["length"] * e[col] for e in edges) / km     # length-weighted average risk

rows = []
for col, mult in (("risk", 1.0), ("risk_night", 1.5)):            # the app multiplies lambda by 1.5 at night
    base = [route(a, b, 0, col) for a, b in pairs]                 # lambda = 0 is the shortest route
    for lam in (0.5, 1, 2, 5, 10):
        res = [route(a, b, lam * mult, col) for a, b in pairs]
        rows.append({"score": "night" if col == "risk_night" else "day", "lambda (slider)": lam,
                     "extra distance %": 100 * sum(k / b0[0] - 1 for (k, _), b0 in zip(res, base)) / len(pairs),
                     "risk reduction %": 100 * sum(1 - rk / b0[1] for (_, rk), b0 in zip(res, base) if b0[1] > 0) / len(pairs),
                     "trips that change route %": 100 * sum(abs(k - b0[0]) > 1 for (k, _), b0 in zip(res, base)) / len(pairs)})
print(pd.DataFrame(rows).round(1).to_string(index=False))
