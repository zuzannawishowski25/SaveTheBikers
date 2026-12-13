# SaveTheBikers
An interactive/visual routing example in which a user selects a starting point and destination in New York City. At least two alternative routes will be displayed: a conventional shortest/fastest route and a safety-optimized route.

## Run the web app

```bash
pip install -r requirements.txt
# once, to build the inputs (both are gitignored):
#   risk_model.ipynb    -> cache/edge_risk.csv -> manhattan_bike.graphml
python app.py
```

Open http://127.0.0.1:5000. Type an address and press Enter (or click the map twice), then compare three routes:

| Route | Edge cost |
|---|---|
| Shortest | `length` |
| Bike-lane preferred | `length × 1.5` if the street has no bike lane |
| Risk-aware | `length × (1 + λ · risk)`; λ is the slider |

Two optional preferences apply to the risk-aware route. **Prefer fewer turns** adds 60 meters of routing cost for junction heading changes of at least 45°. **Prefer residential streets** subtracts 3% of the segment length from its cost on OpenStreetMap residential and living streets, or 5% if the segment is also mapped as one-way with one traffic lane. The displayed distance and risk use the actual route. Street tags are a proxy for local streets and do not measure traffic volume.

Benchmarks and rationale are in the [turn penalty decision note](docs/turn-penalty-evaluation.md).

### Files
- `app.py`: Flask backend. Loads the graph and risk scores once, runs Dijkstra (`/api/route`), searches addresses through OpenStreetMap Nominatim limited to Manhattan (`/api/geocode`), and serves the risk overlay (`/api/risk_layer`).
- `templates/index.html`: the Leaflet map page (search, click/drag pins, safety slider, route cards, directions, risk overlay).

Address search follows Nominatim's usage policy: it searches when you press Enter, not as you type, so keep it to demo traffic.
