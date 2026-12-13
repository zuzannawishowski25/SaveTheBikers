"""Evaluate routing preferences on a fixed set of Manhattan trips by day and at night."""

import argparse
import csv
from itertools import permutations, product
from pathlib import Path

import pandas as pd

from app import DEFAULT_LAMBDA, G, HIGH_RISK, MAX_SNAP_M, NIGHT_LAMBDA_BOOST, snap
from route_preferences import risk_cost, route_turns, shortest_edges

# Public campus entrances and landmarks geocoded once with NYC Planning GeoSearch.
PLACES = {
    "NYSE": (40.707195, -74.011149),  # 11 Wall Street
    "Hunter College": (40.767727, -73.964719),  # 904 Lexington Avenue
    "Columbia College": (40.807976, -73.963192),  # Morningside, 2960 Broadway
    "Hunter Silberman": (40.799920, -73.939360),  # 2180 Third Avenue
    "World Trade Center": (40.711541, -74.011421),  # Oculus, 185 Greenwich Street
    "Baruch College": (40.740196, -73.983318),  # 55 Lexington Avenue
    "Lincoln Center": (40.772826, -73.983019),  # 10 Lincoln Center Plaza
    "The Met": (40.779393, -73.963409),  # Met Fifth Avenue
    "BMCC": (40.718857, -74.011849),  # 199 Chambers Street
    "John Jay College": (40.770887, -73.989726),  # 524 West 59th Street
    "CUNY Graduate Center": (40.748527, -73.983641),  # 365 Fifth Avenue
    "City College": (40.819839, -73.950866),  # 160 Convent Avenue
    "CUNY School of Public Health": (40.807529, -73.944131),  # 55 West 125th Street
    "Macaulay Honors College": (40.774135, -73.980107),  # 35 West 67th Street
    "Guttman Community College": (40.752909, -73.984116),  # 50 West 40th Street
    "Hunter MFA": (40.723655, -74.008427),  # 205 Hudson Street
    "Hunter-Bellevue Nursing": (40.7082321, -74.0143778),  # Rector St at Washington St
}
TRIPS = {
    "comparison": [
        ("NYSE", "Hunter College"),
        ("Columbia College", "Hunter Silberman"),
        ("World Trade Center", "Baruch College"),
        ("Lincoln Center", "The Met"),
        ("BMCC", "John Jay College"),
        ("John Jay College", "Hunter College"),
        ("CUNY Graduate Center", "Baruch College"),
        ("Baruch College", "BMCC"),
        ("City College", "Hunter Silberman"),
        ("CUNY School of Public Health", "Hunter College"),
        ("Macaulay Honors College", "Guttman Community College"),
        ("BMCC", "Hunter MFA"),
    ],
    "holdout": [
        ("City College", "John Jay College"),
        ("Hunter Silberman", "Guttman Community College"),
        ("CUNY School of Public Health", "Macaulay Honors College"),
        ("Baruch College", "Hunter-Bellevue Nursing"),
    ],
}
TURN_PENALTIES = (0, 10, 25, 50)
MODES = {
    "Day": ("risk", DEFAULT_LAMBDA),
    "Night": ("risk_night", DEFAULT_LAMBDA * NIGHT_LAMBDA_BOOST),
}


def campus_suite():
    roster = Path(__file__).with_name("manhattan_campuses.csv")
    with roster.open(newline="", encoding="utf-8") as file:
        places = {
            row["campus"]: (float(row["latitude"]), float(row["longitude"]))
            for row in csv.DictReader(file)
        }
    return places, {"campus_pairs": permutations(places, 2)}


def route_metrics(path, risk_key):
    edges = [G.edges[edge] for edge in path]
    distance = sum(edge["length"] for edge in edges)
    risk_distance = sum(edge["length"] * edge[risk_key] for edge in edges)
    return {
        "distance_m": distance,
        "turns": route_turns(G, path),
        "bike_lane_pct": 100 * sum(e["length"] for e in edges if e["bike_lane"]) / distance,
        "residential_pct": 100 * sum(e["length"] for e in edges if e["local_road"]) / distance,
        "single_lane_oneway_m": sum(e["length"] for e in edges if e["single_lane_oneway"]),
        "high_risk_m": sum(e["length"] for e in edges if e[risk_key] >= HIGH_RISK),
        "mean_risk": risk_distance / distance,
        "risk_score_km": risk_distance / 1000,
    }


def evaluate(penalties, compare_residential=False, suite="original"):
    rows = []
    residential_options = (False, True) if compare_residential else (False,)
    places, trip_groups = campus_suite() if suite == "campuses" else (PLACES, TRIPS)
    snapped = {name: snap(*coords) for name, coords in places.items()}
    for group, trips in trip_groups.items():
        for start, end in trips:
            origin, start_snap = snapped[start]
            destination, end_snap = snapped[end]
            if origin == destination or max(start_snap, end_snap) > MAX_SNAP_M:
                raise ValueError(f"{start} to {end} cannot be snapped to distinct nearby nodes.")
            origin_data = {
                "group": group, "start": start, "end": end,
                "start_snap_m": start_snap, "end_snap_m": end_snap,
            }
            for mode, (risk_key, risk_weight) in MODES.items():
                def baseline_cost(edge):
                    return risk_cost(edge, risk_key, risk_weight, prefer_local=False)

                baseline_path = shortest_edges(G, origin, destination, baseline_cost)
                baseline = route_metrics(baseline_path, risk_key)
                for penalty, residential in product(penalties, residential_options):
                    def cost(edge):
                        return risk_cost(edge, risk_key, risk_weight, prefer_local=residential)

                    path = shortest_edges(G, origin, destination, cost, penalty) if penalty or residential else baseline_path
                    values = route_metrics(path, risk_key)
                    rows.append({
                        **origin_data, "mode": mode, "turn_penalty_m": penalty,
                        "residential_preference": residential, "changed_path": path != baseline_path,
                        **values, **{f"delta_{key}": value - baseline[key] for key, value in values.items()},
                    })
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True, help="write per-trip metrics")
    parser.add_argument(
        "--suite", choices=("original", "campuses"), default="original",
        help="run the original trips or every ordered pair of Manhattan campus endpoints",
    )
    parser.add_argument(
        "--turn-penalties", metavar="METERS", nargs="+", type=int, default=TURN_PENALTIES,
        help="turn penalties in meters of routing cost (the 0 m baseline is always included)",
    )
    parser.add_argument(
        "--compare-residential", action="store_true",
        help="run each setting with the single-lane one-way discount off and on",
    )
    args = parser.parse_args()
    if any(value < 0 for value in args.turn_penalties):
        parser.error("turn penalties must be nonnegative")
    frame = evaluate(sorted({0, *args.turn_penalties}), args.compare_residential, args.suite)
    frame.to_csv(args.csv, index=False, float_format="%.5f")
    summary = frame.groupby(["group", "mode", "turn_penalty_m", "residential_preference"]).agg(
        changed=("changed_path", "sum"),
        turns=("delta_turns", "mean"),
        distance_m=("delta_distance_m", "mean"),
        worst_detour_m=("delta_distance_m", "max"),
        mean_risk=("delta_mean_risk", "mean"),
        risk_score_km=("delta_risk_score_km", "mean"),
        single_lane_oneway_m=("delta_single_lane_oneway_m", "mean"),
    )
    print(summary.round(4).to_string())


if __name__ == "__main__":
    main()
