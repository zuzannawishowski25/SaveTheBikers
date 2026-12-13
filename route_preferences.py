"""Route preferences on the existing directed bike graph."""

from heapq import heappop, heappush
from itertools import count, pairwise
from math import atan2, cos, degrees, radians
import re

import networkx as nx

TURN_ANGLE = 45
SINGLE_LANE_DISCOUNT = 0.03
LOCAL_ROADS = {"residential", "living_street"}
AVENUE_NAME = re.compile(r"\bavenue\b", re.IGNORECASE)
MOTOR_ROADS = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
    "residential", "living_street", "service", "road",
}
MOTOR_ROADS |= {f"{road}_link" for road in MOTOR_ROADS}


def avenue_without_lane(edge):
    """Match named avenue road segments using the app's mapped bike-lane flag."""
    names = edge.get("name")
    highways = edge.get("highway")
    names = names if isinstance(names, list) else [names]
    highways = highways if isinstance(highways, list) else [highways]
    return (
        not edge["bike_lane"]
        and any(tag in MOTOR_ROADS for tag in highways)
        and any(AVENUE_NAME.search(name) for name in names if isinstance(name, str))
    )


def edge_coordinates(graph, u, v, edge):
    """Return edge coordinates in the direction of travel."""
    start = (graph.nodes[u]["y"], graph.nodes[u]["x"])
    end = (graph.nodes[v]["y"], graph.nodes[v]["x"])
    if "geometry" not in edge:
        return [start, end]
    points = [(lat, lon) for lon, lat in edge["geometry"].coords]

    def endpoint_error(a, b):
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2

    if endpoint_error(points[-1], start) + endpoint_error(points[0], end) < (
        endpoint_error(points[0], start) + endpoint_error(points[-1], end)
    ):
        points.reverse()
    return points


def bearing(a, b):
    east = (b[1] - a[1]) * cos(radians((a[0] + b[0]) / 2))
    return degrees(atan2(east, b[0] - a[0]))


def prepare_preferences(graph):
    for u, v, _, edge in graph.edges(keys=True, data=True):
        points = edge_coordinates(graph, u, v, edge)
        headings = [bearing(a, b) for a, b in pairwise(points) if a != b]
        edge["departure"] = headings[0] if headings else None
        edge["arrival"] = headings[-1] if headings else None
        edge["unlaned_avenue"] = avenue_without_lane(edge)

        highway = edge.get("highway")
        road_types = set(highway) if isinstance(highway, list) else {highway}
        edge["local_road"] = bool(road_types) and road_types <= LOCAL_ROADS
        lanes = edge.get("lanes")
        lane_counts = lanes if isinstance(lanes, list) else [lanes]
        edge["single_lane_oneway"] = (
            edge["local_road"]
            and edge.get("oneway") is True
            and bool(lane_counts)
            and all(str(value) == "1" for value in lane_counts)
        )


def is_turn(incoming, outgoing):
    if incoming is None or outgoing is None:
        return False
    return abs((outgoing - incoming + 180) % 360 - 180) >= TURN_ANGLE


def route_turns(graph, edges):
    return sum(
        is_turn(graph.edges[a]["arrival"], graph.edges[b]["departure"])
        for a, b in pairwise(edges)
    )


def risk_cost(
    edge, risk_key, risk_weight, prefer_local, *,
    residential_discount=SINGLE_LANE_DISCOUNT, avenue_penalty=0,
):
    discount = residential_discount if prefer_local and edge["single_lane_oneway"] else 0
    avenue_cost = avenue_penalty if avenue_penalty and edge["unlaned_avenue"] else 0
    return edge["length"] * (1 + risk_weight * edge[risk_key] - discount) + edge["length"] * avenue_cost


def shortest_edges(graph, origin, destination, cost, turn_penalty=0):
    """Return exact (u, v, key) edges, including parallel-edge choices."""
    if not turn_penalty:
        path = nx.shortest_path(
            graph, origin, destination,
            weight=lambda u, v, edges: min(cost(edge) for edge in edges.values()),
        )
        return [
            (u, v, min(graph[u][v], key=lambda key: cost(graph[u][v][key])))
            for u, v in pairwise(path)
        ]

    # Dijkstra states are incoming edges. The cost of leaving an intersection
    # can differ depending on how the route entered it.
    tie_breaker = count()
    queue = [(0, next(tie_breaker), origin, None)]
    distance = {None: 0}
    previous = {}
    while queue:
        total, _, node, incoming = heappop(queue)
        if total != distance[incoming]:
            continue
        if node == destination:
            route = []
            while incoming is not None:
                route.append(incoming)
                incoming = previous[incoming]
            return route[::-1]

        arrival = graph.edges[incoming]["arrival"] if incoming is not None else None
        for _, neighbor, key, data in graph.out_edges(node, keys=True, data=True):
            outgoing = (node, neighbor, key)
            candidate = total + cost(data)
            if is_turn(arrival, data["departure"]):
                candidate += turn_penalty
            if candidate < distance.get(outgoing, float("inf")):
                distance[outgoing] = candidate
                previous[outgoing] = incoming
                heappush(queue, (candidate, next(tie_breaker), neighbor, outgoing))
    raise nx.NetworkXNoPath(f"No bikeable route from {origin} to {destination}.")
