"""Find a minimum-cost route with an optional hard limit on actual distance."""

from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import count
from math import inf

import networkx as nx

from route_preferences import is_turn

DISTANCE_TOLERANCE_M = 1e-7
PROPOSED_TURN_PENALTY_M = 60
PROPOSED_RESIDENTIAL_DISCOUNT = 0.05
PROPOSED_MAX_DETOUR = 0.15
PROPOSED_AVENUE_PENALTY = 2


@dataclass(eq=False)
class Label:
    edge: tuple | None
    meters: float
    cost: float
    previous: "Label | None"


def minimum_cost_edges(
    graph, origin, destination, edge_cost, turn_penalty, cost_to_destination,
    *, max_distance=None, distance_to_destination=None,
):
    """Minimize edge and turn costs, with distance tracked separately from cost.

    The two destination bounds omit turn costs and come from reverse
    shortest-path searches. They can only underestimate the remaining cost
    and distance of a feasible continuation.
    """
    if origin not in cost_to_destination:
        raise nx.NetworkXNoPath(f"No bikeable route from {origin} to {destination}.")
    if max_distance is not None and distance_to_destination is None:
        raise ValueError("A distance bound requires shortest distances to the destination.")

    order = count()
    start = Label(None, 0, 0, None)
    queue = [(cost_to_destination[origin], next(order), origin, start)]
    labels_by_edge = {None: [start]}
    while queue:
        _, _, node, current = heappop(queue)
        if current not in labels_by_edge[current.edge]:
            continue
        if node == destination:
            route = []
            while current.edge is not None:
                route.append(current.edge)
                current = current.previous
            return route[::-1]

        arrival = graph.edges[current.edge]["arrival"] if current.edge is not None else None
        for _, neighbor, key, data in graph.out_edges(node, keys=True, data=True):
            bound = cost_to_destination.get(neighbor)
            if bound is None:
                continue
            meters = current.meters + data["length"]
            if max_distance is not None and (
                meters + distance_to_destination.get(neighbor, inf)
                > max_distance + DISTANCE_TOLERANCE_M
            ):
                continue

            edge = (node, neighbor, key)
            cost = current.cost + edge_cost(data)
            if is_turn(arrival, data["departure"]):
                cost += turn_penalty

            existing = labels_by_edge.get(edge, [])
            # At the same incoming edge, a cheaper path can replace another
            # path only if it also leaves at least as much of the distance budget.
            if any(label.cost <= cost and (max_distance is None or label.meters <= meters)
                   for label in existing):
                continue
            candidate = Label(edge, meters, cost, current)
            labels_by_edge[edge] = [
                label for label in existing
                if not (cost <= label.cost and (max_distance is None or meters <= label.meters))
            ] + [candidate]
            heappush(queue, (cost + bound, next(order), neighbor, candidate))
    raise nx.NetworkXNoPath(f"No bikeable route within the distance cap from {origin} to {destination}.")
