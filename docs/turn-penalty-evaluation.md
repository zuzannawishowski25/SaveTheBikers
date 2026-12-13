# Proposal to add a turn penalty to the risk-aware route

Add a fixed **60 m per turn** to the risk-aware route cost. The proposal keeps the shortest-distance and bike-lane routes as comparison baselines. The turn penalty is currently available in the offline evaluator.

## How it enters the route cost

With the residential preference off, the proposed cost adds 60 m for each counted turn.

```text
sum over edges [length_m × (1 + risk_weight × edge_risk)]
+ 60 × number_of_turns
```

A turn is an absolute heading change of at least 45° between the incoming and outgoing directed edges at a junction. The search tracks the incoming edge so that it can calculate the cost of taking the next edge. The penalty is measured in meters of routing cost. Reported distance uses the actual edge lengths. When the residential preference is on, the route cost also subtracts its per-edge discount from the first term.

## Results

The evaluator used 16 fixed Manhattan trips, including the four originally requested trips and a four-trip holdout group. Each trip ran with the daytime and nighttime risk scores, using the app's usual risk weights. The residential preference was off in both sweeps. All results are relative to the **0 m** turn penalty.

| Penalty | Day turns saved per trip | Day distance change per trip | Day total modeled risk change | Night turns saved per trip | Night distance change per trip | Night total modeled risk change |
|---:|---:|---:|---:|---:|---:|---:|
| 0 m | 0.00 | 0.0 m | 0.00% | 0.00 | 0.0 m | 0.00% |
| 10 m | 0.13 | +0.1 m | +0.02% | 0.00 | 0.0 m | 0.00% |
| 25 m | 0.25 | −1.2 m | +0.12% | 0.13 | <+0.1 m | +0.03% |
| 50 m | 1.00 | −39.4 m | +1.72% | 0.88 | −6.9 m | +0.62% |
| 60 m | 1.56 | −53.4 m | +2.89% | 1.38 | −11.0 m | +1.17% |
| 70 m | 1.69 | −53.5 m | +3.11% | 1.44 | −10.6 m | +1.24% |

Negative distance changes mean shorter routes. Total modeled risk is the sum of segment length in kilometers multiplied by the segment's risk score, pooled across the trips for each time of day. The percentages show changes in that proxy. The model has no cyclist exposure counts and the sample is small, so the result supports a provisional routing preference.

## Why 60 m

Moving from 50 to 60 m saved another **0.56 turns and 14.0 m per daytime trip**, and **0.50 turns and 4.1 m per nighttime trip**. The increase in pooled modeled risk versus 50 m was **1.15% by day** and **0.55% at night**. Moving from 60 to 70 m saved just two additional daytime turns and one nighttime turn across the 16 trips. The average distance barely changed, and the risk proxy rose again in both modes.

The biggest tradeoff was **World Trade Center to Baruch College by day**. Moving from 50 to 60 m cut five turns and about 301 m on that route, while its average risk score rose by 0.10 on the 0–1 scale. That one trip accounted for about 82% of the daytime increase in total modeled risk between those settings. This makes it a useful route to inspect before adopting the penalty.

## Reproduce

Generate the graph and risk scores using `risk_model.ipynb`, then run this from the repository root.

```sh
python evaluate_route_preferences.py --turn-penalties 0 10 25 50 60 70 --csv cache/cuny-turn-penalties.csv
```
