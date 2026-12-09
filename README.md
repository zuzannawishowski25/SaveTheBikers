# SaveTheBikers
An interactive/visual routing example in which a user selects a starting point and destination in New York City. At least two alternative routes will be displayed: a conventional shortest/fastest route and a safety-optimized route.

## Run the web app

```bash
pip install -r requirements.txt
# once, to build the inputs (both are gitignored):
#   bike_routing.ipynb  -> manhattan_bike.graphml
#   risk_model.ipynb    -> cache/edge_risk.csv
python app.py
```

Open http://127.0.0.1:5000. Type an address and press Enter (or click the map twice), then compare three routes:

| Route | Edge cost |
|---|---|
| Shortest | `length` |
| Bike-lane preferred | `length × 1.5` if the street has no bike lane |
| Safest | `length × (1 + λ · risk)`; λ is the slider |

### Files
- `app.py`: Flask backend. Loads the graph and risk scores once, runs Dijkstra (`/api/route`), searches addresses through OpenStreetMap Nominatim limited to Manhattan (`/api/geocode`), and serves the risk overlay (`/api/risk_layer`).
- `templates/index.html`: the Leaflet map page (search, click/drag pins, safety slider, route cards, directions, risk overlay).

Address search follows Nominatim's usage policy: it searches when you press Enter, not as you type, so keep it to demo traffic.
