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
| Risk-aware | `sum(length × (1 + λ · risk − eligible discount + avenue penalty)) + 60 m × turns`, subject to a 15% distance cap |

The app uses the former slider maximum as a fixed risk weight, λ = 10 by day and 15 at night. The maximum actual riding distance is 115% of the shortest bikeable route, and the router can choose a route below that limit. The risk-aware route applies a 5% cost discount on residential and living streets with both one-way and one-traffic-lane tags. It adds 2 m of cost per meter on named avenues without a mapped bike lane. Route cards show actual distance, turns, and distance on the penalized avenues.

The [turn penalty evaluation](docs/turn-penalty-evaluation.md) documents the initial sweep behind the 60 m setting.

### Files
- `app.py`: Flask backend. Loads the graph and risk scores once, computes the comparison routes and the capped risk-aware route (`/api/route`), searches addresses through OpenStreetMap Nominatim limited to Manhattan (`/api/geocode`), and serves the risk overlay (`/api/risk_layer`).
- `templates/index.html`: the Leaflet map page (search, click/drag pins, safety slider, route cards, directions, risk overlay).

Address search follows Nominatim's usage policy: it searches when you press Enter, not as you type, so keep it to demo traffic.

### Campus route benchmark

The campus suite uses one endpoint per distinct site in [the campus roster](manhattan_campuses.csv), including the two Manhattan CUNY community colleges. Programs that share a campus use the same endpoint. It runs every campus pair in both directions for day and night.

```sh
python evaluate_route_preferences.py --suite campuses --turn-penalties 0 --compare-residential --csv cache/campus-residential-results.csv
```

To compare specific single-lane one-way discounts, pass percentages to the evaluator. It includes the 0% baseline.

```sh
python evaluate_route_preferences.py --suite campuses --turn-penalties 0 --residential-discounts 3 5 10 --csv cache/campus-residential-sweep.csv
```

The original landmark suite is still the default. Its former Hunter Brookdale endpoint has been replaced with the current Hunter-Bellevue School of Nursing location.

The offline cap experiment compares shortest-distance, uncapped preference, and capped preference routes. Its defaults are a 60 m turn penalty, a 5% single-lane one-way discount, and a maximum distance 15% above the shortest bike route.

```sh
python evaluate_capped_routes.py --csv cache/campus-capped-results.csv
```

### Landmark holdout

The [landmark roster](manhattan_landmarks.csv) and [fixed trips](manhattan_landmark_trips.csv) define 40 pairs of Manhattan landmarks, with both directions included. Each target from 1 to 10 miles has eight directional trips. Both directions must be within half a mile of the target on the saved bike graph. The routes and their reverses share the same distance band and direction category.

The direction labels use endpoint displacement relative to Manhattan's street grid, with a northbound avenue axis about 29° east of geographic north. Crosstown examples cover the 1–3 mile bands. North–south and mixed examples cover all ten. The landmarks were selected using only geography and shortest-route length, and their snapped graph nodes are separate from the campus and original landmark benchmarks. Addresses were located with [NYC Planning GeoSearch](https://geosearch.planninglabs.nyc/docs/).

Once the campus experiments have fixed a configuration, run it on the holdout. The CSV includes the distance and direction group for each route.

```sh
python evaluate_capped_routes.py --suite landmarks --csv cache/landmark-holdout-results.csv
```

To evaluate the live branch settings with the fixed risk weight and avenue penalty:

```sh
python evaluate_capped_routes.py --suite landmarks --day-risk-weight 10 --avenue-penalty 2 --csv cache/landmark-live-settings.csv
```
