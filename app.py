"""
SaveTheBikers web app.

Serves a map page where a rider enters (or clicks) a start and destination, and returns three
routes computed on the same graph as bike_routing.ipynb:

  - Shortest:            Dijkstra on segment length
  - Bike-lane preferred: streets without a bike lane cost 1.5x their length
  - Risk-aware:         fixed weighted risk, turn and avenue costs, and a residential preference under a distance cap

For rides between 7 PM and 6 AM the Safest route uses the night risk score (risk_night, built from
night-time crashes only) and lambda is multiplied by NIGHT_LAMBDA_BOOST.

Run (from the repo folder, after both notebooks have been run once):
    pip install -r requirements.txt
    python app.py
then open http://127.0.0.1:5000
"""
import os
import re
import json
import math
from functools import lru_cache
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import networkx as nx
import osmnx as ox
import pandas as pd
from flask import Flask, jsonify, render_template, request

from capped_routing import (
    PROPOSED_AVENUE_PENALTY, PROPOSED_MAX_DETOUR, PROPOSED_RESIDENTIAL_DISCOUNT,
    PROPOSED_TURN_PENALTY_M, minimum_cost_edges,
)
from route_preferences import (
    edge_coordinates, prepare_preferences, risk_cost, route_turns, shortest_edges,
)

GRAPH_FILE = "manhattan_bike.graphml"
RISK_FILE = "cache/edge_risk.csv"

OFF_LANE_PENALTY = 1.5      # same as bike_routing.ipynb
DEFAULT_LAMBDA = 2.0        # original benchmark weight
MAX_LAMBDA = 10.0            # former slider maximum, now the live daytime weight
HIGH_RISK = 0.7             # a segment with risk above this counts as "high risk" in the stats
MAX_SNAP_M = 300            # reject points farther than this from the street network
SPEED_KMH = 15              # riding speed used for time estimates
NIGHT_FROM, NIGHT_TO = 19, 6   # night = 7 PM to 6 AM (same as risk_model.ipynb and the page)
NIGHT_LAMBDA_BOOST = 1.5       # at night safety counts 1.5x more (lower visibility); 1.0 = night score only

# Manhattan bounding box (from the Nominatim result for "Manhattan"), used to keep searches local
VIEWBOX = (-74.0472, 40.8820, -73.9068, 40.6797)   # west, north, east, south

BIKE_LANE_VALUES = {"cycleway", "lane", "track", "opposite_lane", "opposite_track"}
TAG_KEYS = ["highway", "cycleway", "cycleway:left", "cycleway:right", "cycleway:both"]


def has_bike_lane(data):
    """Same rule as both notebooks."""
    text = " ".join(str(data.get(k, "")) for k in TAG_KEYS)
    return bool(BIKE_LANE_VALUES & set(re.findall(r"[a-z_]+", text)))


def street_name(data):
    name = data.get("name", "")
    if isinstance(name, list):
        name = " / ".join(name)
    name = str(name).strip("[]'\" ")
    return name or str(data.get("highway", "path")).strip("[]'\" ")


# ---------------------------------------------------------------- load the graph once at startup
print("Loading street graph...")
G = ox.load_graphml(GRAPH_FILE)

risk_table = {}
HAS_NIGHT = False
if os.path.exists(RISK_FILE):
    r = pd.read_csv(RISK_FILE)
    HAS_NIGHT = "risk_night" in r.columns
    if not HAS_NIGHT:
        print("No risk_night column: rerun risk_model.ipynb for the night score. Using the day score at night.")
    rn = r.risk_night if HAS_NIGHT else r.risk
    # night crashes per km per year (the all-hours rate times the street's estimated night share), for display
    nrate = r.crash_rate * r.night_share if HAS_NIGHT else r.crash_rate
    risk_table = {(u, v, k): vals for u, v, k, *vals
                  in zip(r.u, r.v, r.key, r.risk, r.crash_rate, rn, nrate)}
else:
    print(f"WARNING: {RISK_FILE} not found; run risk_model.ipynb. Routing will use zero risk scores.")

for u, v, k, d in G.edges(keys=True, data=True):
    d["length"] = float(d["length"])
    d["bike_lane"] = has_bike_lane(d)
    d["risk"], d["crash_rate"], d["risk_night"], d["night_crash_rate"] = (
        float(x) for x in risk_table.get((u, v, k), (0.0, 0.0, 0.0, 0.0)))
    d["bike_cost"] = d["length"] * (1.0 if d["bike_lane"] else OFF_LANE_PENALTY)

prepare_preferences(G)

print(f"{G.number_of_nodes():,} intersections, {G.number_of_edges():,} segments, "
      f"risk on {len(risk_table):,}")

app = Flask(__name__)


# ---------------------------------------------------------------- routing
def describe(edges, rk="risk", ck="crash_rate"):
    """Geometry and summary statistics for the exact directed edges chosen."""
    segments = []
    total = on_lane = local = single_lane_oneway = unlaned_avenue = risk_m = high_m = crash_exp = 0.0
    for u, v, key in edges:
        d = G.edges[u, v, key]
        coords = [[round(lat, 6), round(lon, 6)] for lat, lon in edge_coordinates(G, u, v, d)]
        L = d["length"]
        total += L
        on_lane += L if d["bike_lane"] else 0
        local += L if d["local_road"] else 0
        single_lane_oneway += L if d["single_lane_oneway"] else 0
        unlaned_avenue += L if d["unlaned_avenue"] else 0
        risk_m += L * d[rk]
        high_m += L if d[rk] >= HIGH_RISK else 0
        crash_exp += d[ck] * L / 1000                    # past crashes / yr along the route
        segments.append({"coords": coords, "risk": round(d[rk], 3),
                         "bike_lane": d["bike_lane"], "name": street_name(d)})
    total = max(total, 1e-9)
    return {
        "segments": segments,
        "km": round(total / 1000, 2),
        "distance_m": total,
        "minutes": round(total / 1000 / SPEED_KMH * 60),
        "pct_bike_lane": round(100 * on_lane / total),
        "pct_local_road": round(100 * local / total),
        "pct_single_lane_oneway": round(100 * single_lane_oneway / total),
        "unlaned_avenue_m": unlaned_avenue,
        "turns": route_turns(G, edges),
        "avg_risk": round(risk_m / total, 3),
        "pct_high_risk": round(100 * high_m / total),
        "crashes_per_year": round(crash_exp, 1),
        "turn_list": turn_list(segments),
    }


def turn_list(segments):
    """Collapse consecutive segments on the same street: [(street, meters), ...]."""
    out = []
    for s in segments:
        L = sum(haversine(a, b) for a, b in zip(s["coords"][:-1], s["coords"][1:]))
        if out and out[-1]["street"] == s["name"]:
            out[-1]["m"] += L
        else:
            out.append({"street": s["name"], "m": L})
    return [{"street": o["street"], "m": round(o["m"])} for o in out if o["m"] >= 15]


def haversine(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def snap(lat, lon):
    node, dist = ox.distance.nearest_nodes(G, X=lon, Y=lat, return_dist=True)
    return node, dist


@app.get("/")
def index():
    return render_template(
        "index.html",
        detour_cap_pct=round(PROPOSED_MAX_DETOUR * 100),
    )


@app.get("/api/route")
def api_route():
    try:
        olat, olon = float(request.args["olat"]), float(request.args["olon"])
        dlat, dlon = float(request.args["dlat"]), float(request.args["dlon"])
        hour = int(request.args.get("time", "12:00").split(":")[0]) % 24
    except (KeyError, ValueError):
        return jsonify(error="Need numeric olat, olon, dlat, dlon."), 400

    night = hour >= NIGHT_FROM or hour < NIGHT_TO
    rk, ck = ("risk_night", "night_crash_rate") if night else ("risk", "crash_rate")
    lam_used = MAX_LAMBDA * NIGHT_LAMBDA_BOOST if night else MAX_LAMBDA

    orig, od = snap(olat, olon)
    dest, dd = snap(dlat, dlon)
    if od > MAX_SNAP_M or dd > MAX_SNAP_M:
        which = "start" if od > MAX_SNAP_M else "destination"
        return jsonify(error=f"The {which} is outside the Manhattan street network. "
                             "Pick a point in Manhattan."), 400
    if orig == dest:
        return jsonify(error="Start and destination are the same intersection."), 400

    def cost(edge):
        return risk_cost(
            edge, rk, lam_used, True, residential_discount=PROPOSED_RESIDENTIAL_DISCOUNT,
            avenue_penalty=PROPOSED_AVENUE_PENALTY,
        )

    try:
        shortest = shortest_edges(G, orig, dest, lambda edge: edge["length"])
        bike_lane = shortest_edges(G, orig, dest, lambda edge: edge["bike_cost"])
        reverse = G.reverse(copy=False)
        distances = nx.single_source_dijkstra_path_length(reverse, dest, weight="length")
        costs = nx.single_source_dijkstra_path_length(
            reverse, dest, weight=lambda u, v, edges: min(cost(edge) for edge in edges.values()),
        )
        proposed = minimum_cost_edges(
            G, orig, dest, cost, PROPOSED_TURN_PENALTY_M, costs,
            max_distance=distances[orig] * (1 + PROPOSED_MAX_DETOUR),
            distance_to_destination=distances,
        )
    except nx.NetworkXNoPath:
        return jsonify(error="No bikeable route between those points."), 404

    out = {}
    base = distances[orig]
    for name, edges in (("shortest", shortest), ("bike_lane", bike_lane), ("safest", proposed)):
        stats = describe(edges, rk, ck)
        stats["nodes"] = len(edges) + 1
        stats["extra_pct"] = round(100 * (stats["distance_m"] / base - 1), 1) if base else 0
        out[name] = stats
    return jsonify(routes=out, snapped={"start": [G.nodes[orig]["y"], G.nodes[orig]["x"]],
                                        "end": [G.nodes[dest]["y"], G.nodes[dest]["x"]]},
                   lam=MAX_LAMBDA, lam_used=lam_used, night=night, night_score=night and HAS_NIGHT,
                   night_boost=NIGHT_LAMBDA_BOOST)


@app.get("/api/geocode")
def api_geocode():
    """Address search via OpenStreetMap Nominatim, limited to Manhattan.
    Nominatim's usage policy: max 1 request/second, identify the app, no autocomplete-as-you-type."""
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify(results=[])
    return jsonify(results=_geocode(q))


@lru_cache(maxsize=512)
def _geocode(q):
    params = {"q": q, "format": "jsonv2", "limit": 5, "bounded": 1, "countrycodes": "us",
              "viewbox": ",".join(map(str, VIEWBOX))}
    req = Request("https://nominatim.openstreetmap.org/search?" + urlencode(params),
                  headers={"User-Agent": "SaveTheBikers student project (Hunter College)"})
    try:
        with urlopen(req, timeout=8) as resp:
            data = json.load(resp)
    except Exception as e:
        print("geocode failed:", e)
        return []
    return [{"label": d["display_name"].replace(", United States", ""),
             "lat": float(d["lat"]), "lon": float(d["lon"])} for d in data]


@lru_cache(maxsize=1)
def _risk_layer():
    """Every physical street once, with its risk, for the optional heat overlay."""
    seen, feats = set(), []
    for u, v, k, d in G.edges(keys=True, data=True):
        sid = (min(u, v), max(u, v), k)
        if sid in seen:
            continue
        seen.add(sid)
        if "geometry" in d:
            coords = [[round(lon, 5), round(lat, 5)] for lon, lat in d["geometry"].simplify(0.00002).coords]
        else:
            coords = [[round(G.nodes[n]["x"], 5), round(G.nodes[n]["y"], 5)] for n in (u, v)]
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
                      "properties": {"r": round(d["risk"], 2), "rn": round(d["risk_night"], 2),
                                     "n": street_name(d)}})
    return json.dumps({"type": "FeatureCollection", "features": feats})


@app.get("/api/risk_layer")
def api_risk_layer():
    return app.response_class(_risk_layer(), mimetype="application/json")


if __name__ == "__main__":
    app.run(debug=True, use_reloader=False)
