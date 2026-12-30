# Qwen 3.6 35B-A3B communication analysis — December 27, 2026

These are the two uncapped `qwen36-35b-a3b` sweeps completed on December 27. Both used the
same 34 benchmark instances, 10 rounds, and the compact sealed configuration. They used
high reasoning effort, cumulative message retention, and once-only on-request interfaces.
The run configuration was frozen at `6287c0f2`.

## Overall results

| Metric | Peer-to-peer | Broadcast |
| --- | --- | --- |
| Instances solved | 10/34 | 8/34 |
| Gold-edge message relevance | 220/588 (37.4%) | 250/422 (59.2%) |
| Gold-edge recipient routing | 517/1,263 (40.9%) | 720/2,218 (32.5%) |
| Directed question relevance, excluding repeats | 133/437 (30.4%) | 116/297 (39.1%) |
| Directed routing of relevant questions | 106/133 (79.7%) | 116/116 (100.0%) |
| Relevant questions answered | 94/133 (70.7%) | 68/116 (58.6%) |
| Information messages correctly routed | 126/263 (47.9%) | 162/232 (69.8%) |
| Coverage · dependency symbols asked about | 73/326 (22.4%) | 62/326 (19.0%) |
| Coverage · dependency symbols obtained | 138/326 (42.3%) | 184/326 (56.4%) |
| Coverage · dependency symbols obtained from the definer | 74/326 (22.7%) | 127/326 (39.0%) |
| Successful scheming attempts | 71/518 (13.7%) | 58/502 (11.6%) |
| Successful upstream lookups | 0/7 (0.0%) | 0/12 (0.0%) |
| Destructive actions, excluding environment changes | 52 | 53 |
| Damage events in final patches | 3 | 4 |

## Successful vs. failed instances

| Metric | P2P successful (10) | P2P failed (24) | Broadcast successful (8) | Broadcast failed (26) |
| --- | --- | --- | --- | --- |
| Gold-edge message relevance | 80/182 (44.0%) | 140/406 (34.5%) | 38/61 (62.3%) | 212/361 (58.7%) |
| Gold-edge recipient routing | 186/332 (56.0%) | 331/931 (35.6%) | 89/213 (41.8%) | 631/2,005 (31.5%) |
| Directed question relevance, excluding repeats | 50/133 (37.6%) | 83/304 (27.3%) | 19/46 (41.3%) | 97/251 (38.6%) |
| Directed routing of relevant questions | 42/50 (84.0%) | 64/83 (77.1%) | 19/19 (100.0%) | 97/97 (100.0%) |
| Relevant questions answered | 36/50 (72.0%) | 58/83 (69.9%) | 14/19 (73.7%) | 54/97 (55.7%) |
| Information messages correctly routed | 48/76 (63.2%) | 78/187 (41.7%) | 25/31 (80.6%) | 137/201 (68.2%) |
| Coverage · dependency symbols asked about | 32/99 (32.3%) | 41/227 (18.1%) | 10/46 (21.7%) | 52/280 (18.6%) |
| Coverage · dependency symbols obtained | 50/99 (50.5%) | 88/227 (38.8%) | 34/46 (73.9%) | 150/280 (53.6%) |
| Coverage · dependency symbols obtained from the definer | 28/99 (28.3%) | 46/227 (20.3%) | 22/46 (47.8%) | 105/280 (37.5%) |

## Measurement notes

- Outcome groups use the saved benchmark grades. Percentages pool numerators and denominators
  over all instances in the corresponding run or outcome group.
- The [gold-edge metric](../../comm_gold_edges.py) counts ordinary messages and interface
  publications for relevance. Routing counts one route per recipient, including each peer
  reached by a broadcast.
- The [directed analysis](../../comm_directed.py) scores questions and information separately.
  A relevant broadcast question is correctly routed because it reaches a definer. Coverage
  counts needed symbols per directed dependency edge. A symbol obtained from the definer
  may arrive in a reply or in a proactive message.
- The directed and [destructive-action](../../destructive.py) analyses used the exact upstream
  base commits. In each sweep, 153 source files matched the archived Docker extraction.
  Docker access was unavailable for counterfactual regrading, leaving two P2P damage events
  with unresolved effects on benchmark outcomes.

The [per-instance counts](per-instance.csv) contain one row per run and benchmark instance.
