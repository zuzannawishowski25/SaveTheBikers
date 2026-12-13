"""Compare combined routing preferences with and without a hard distance cap."""

import argparse
from pathlib import Path

import networkx as nx
import pandas as pd

from app import G, MAX_SNAP_M, snap
from capped_routing import (
    DISTANCE_TOLERANCE_M, PROPOSED_MAX_DETOUR, PROPOSED_RESIDENTIAL_DISCOUNT,
    PROPOSED_TURN_PENALTY_M, minimum_cost_edges,
)
from evaluate_route_preferences import MODES, campus_suite, landmark_suite, route_metrics
from route_preferences import risk_cost, shortest_edges


def evaluate(turn_penalty, residential_discount, max_detour, suite="campuses"):
    places, trip_groups = landmark_suite() if suite == "landmarks" else campus_suite()
    snapped = {name: snap(*coords) for name, coords in places.items()}
    if any(distance > MAX_SNAP_M for _, distance in snapped.values()):
        raise ValueError("An endpoint is outside the allowed snap distance.")
    nodes = {name: node for name, (node, _) in snapped.items()}
    if len(set(nodes.values())) != len(nodes):
        raise ValueError("Two endpoints snap to the same bike graph node.")

    origins_by_destination = {name: [] for name in places}
    for group, trips in trip_groups.items():
        for start, end in trips:
            origins_by_destination[end].append((start, group))

    reverse = G.reverse(copy=False)
    rows = []
    for end, destination in nodes.items():
        shortest_distances = nx.single_source_dijkstra_path_length(reverse, destination, weight="length")
        origins = origins_by_destination[end]
        shortest_paths = {
            start: shortest_edges(G, nodes[start], destination, lambda edge: edge["length"])
            for start, _ in origins
        }

        for mode, (risk_key, risk_weight) in MODES.items():
            def cost(edge):
                return risk_cost(
                    edge, risk_key, risk_weight, prefer_local=bool(residential_discount),
                    residential_discount=residential_discount,
                )

            minimum_costs = nx.single_source_dijkstra_path_length(
                reverse, destination, weight=lambda u, v, edges: min(cost(edge) for edge in edges.values())
            )
            for start, group in origins:
                shortest = shortest_paths[start]
                origin = nodes[start]
                shortest_distance = shortest_distances[origin]
                limit = shortest_distance * (1 + max_detour)
                uncapped = minimum_cost_edges(G, origin, destination, cost, turn_penalty, minimum_costs)
                uncapped_distance = sum(G.edges[edge]["length"] for edge in uncapped)
                capped = uncapped
                if uncapped_distance > limit + DISTANCE_TOLERANCE_M:
                    capped = minimum_cost_edges(
                        G, origin, destination, cost, turn_penalty, minimum_costs,
                        max_distance=limit, distance_to_destination=shortest_distances,
                    )

                for variant, path in (("shortest", shortest), ("uncapped", uncapped), ("capped", capped)):
                    stats = route_metrics(path, risk_key)
                    if variant == "capped" and stats["distance_m"] > limit + DISTANCE_TOLERANCE_M:
                        raise RuntimeError(f"Capped route from {start} to {end} exceeded its distance limit.")
                    total_cost = sum(cost(G.edges[edge]) for edge in path) + turn_penalty * stats["turns"]
                    row = {
                        "start": start, "end": end, "mode": mode, "variant": variant,
                        "shortest_distance_m": shortest_distance,
                        "max_distance_m": limit,
                        "detour_pct": 100 * (stats["distance_m"] / shortest_distance - 1),
                        "preference_cost_m": total_cost,
                        "changed_by_cap": capped != uncapped,
                        "turn_penalty_m": turn_penalty,
                        "residential_discount_pct": 100 * residential_discount,
                        **stats,
                    }
                    if suite == "landmarks":
                        row["group"] = group
                    rows.append(row)
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True, help="write route metrics")
    parser.add_argument("--suite", choices=("campuses", "landmarks"), default="campuses",
                        help="select the campus benchmark or the landmark holdout")
    parser.add_argument("--turn-penalty", type=float, default=PROPOSED_TURN_PENALTY_M,
                        help="meters of routing cost per turn")
    parser.add_argument("--residential-discount", type=float, default=100 * PROPOSED_RESIDENTIAL_DISCOUNT,
                        help="percent of eligible street length")
    parser.add_argument("--max-detour", type=float, default=100 * PROPOSED_MAX_DETOUR,
                        help="percent above the shortest bike route")
    args = parser.parse_args()
    if not 0 <= args.turn_penalty < float("inf") or not 0 <= args.max_detour < float("inf"):
        parser.error("turn penalty and max detour must be nonnegative and finite")
    if not 0 <= args.residential_discount < 100:
        parser.error("residential discount must be at least 0 and less than 100")
    results = evaluate(args.turn_penalty, args.residential_discount / 100, args.max_detour / 100, args.suite)
    results.to_csv(args.csv, index=False, float_format="%.6f")
    columns = ["distance_m", "detour_pct", "turns", "single_lane_oneway_m", "bike_lane_pct", "risk_score_km"]
    print(results.groupby(["mode", "variant"])[columns].mean().round(3).to_string())
    print("Routes changed by the cap:")
    print(results.loc[results.variant == "capped"].groupby("mode").changed_by_cap.sum().to_string())


if __name__ == "__main__":
    main()
